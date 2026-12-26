"""Secure, server-owned transaction state. All values are integer training cents."""
import time
import uuid
from .security import hash_secret, verify_secret, token, fingerprint

class BankError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status

def now(): return int(time.time())
def uid(): return uuid.uuid4().hex

def balance(tx, pocket):
    return int(tx.one("SELECT COALESCE(SUM(delta),0) AS total FROM ledger WHERE pocket=?", (pocket,))["total"])

def post(tx, event, kind, entries):
    if len(entries) < 2 or sum(entries.values()) != 0 or any(not x for x in entries.values()):
        raise BankError("Unbalanced ledger event", 500)
    for pocket, delta in entries.items():
        tx.execute("INSERT INTO ledger VALUES (?,?,?,?,?)", (event,pocket,delta,kind,now()))

def audit(tx, event, actor, object_id):
    tx.execute("INSERT INTO audit VALUES (?,?,?,?,?)", (uid(),event,actor,object_id,now()))

def require_amount(cents):
    if type(cents) is not int or not 1 <= cents <= 100000:
        raise BankError("Amount must be 1–100000 training cents")

def seed(db):
    db.initialize()
    with db.transaction(write=True) as tx:
        for account, user, password, pin, cents in [
            ("LAB-1001","alice","Alice-Lab-2026!","246810",100000),
            ("LAB-1002","bob","Bob-Lab-2026!","135790",10000),
            ("LAB-1003","charlie","Charlie-Lab-2026!","987654",25000),
        ]:
            if tx.one("SELECT id FROM accounts WHERE id=?", (account,)):
                continue
            tx.execute("INSERT INTO accounts VALUES (?,?,?,?)",(account,user,hash_secret(password),hash_secret(pin)))
            post(tx,"seed-"+account,"OPENING",{account:cents,"TRAINING_ISSUANCE":-cents})

class Bank:
    def __init__(self, db): self.db = db

    def login(self, username, password):
        with self.db.transaction(write=True) as tx:
            row=tx.one("SELECT * FROM accounts WHERE username=?", (username,))
            if not row or not verify_secret(password,row["password_hash"]):
                raise BankError("Invalid credentials",401)
            raw=token()
            tx.execute("INSERT INTO sessions VALUES (?,?,?)",(fingerprint(raw),row["id"],now()+3600))
            audit(tx,"LOGIN",row["id"],"-")
            return {"token":raw,"account_id":row["id"]}

    def authenticate(self, raw):
        with self.db.transaction() as tx:
            r=tx.one("SELECT account_id,expires FROM sessions WHERE token_hash=?",(fingerprint(raw),))
            if not r or r["expires"] <= now(): raise BankError("Session expired or invalid",401)
            return r["account_id"]

    def logout(self, raw):
        with self.db.transaction(write=True) as tx:
            tx.execute("DELETE FROM sessions WHERE token_hash=?",(fingerprint(raw),))

    def account(self, account):
        with self.db.transaction() as tx:
            rows=tx.all("SELECT event_id,delta,kind,created FROM ledger WHERE pocket=? ORDER BY created DESC,event_id DESC",(account,))
            return {"account_id":account,"balance_cents":balance(tx,account),"history":[dict(r) for r in rows]}

    def pin(self, tx, account, pin):
        row=tx.one("SELECT pin_hash FROM accounts WHERE id=?",(account,))
        if not row or not verify_secret(pin,row["pin_hash"]): raise BankError("Invalid confirmation PIN",403)

    def review(self, sender, recipient, cents):
        require_amount(cents)
        with self.db.transaction(write=True) as tx:
            if sender==recipient or not tx.one("SELECT id FROM accounts WHERE id=?",(recipient,)):
                raise BankError("Invalid recipient")
            if balance(tx,sender)<cents: raise BankError("Insufficient training funds",409)
            transfer=uid()
            tx.execute("INSERT INTO transfers VALUES (?,?,?,?,?,?)",(transfer,sender,recipient,cents,"REVIEW",now()+300))
            audit(tx,"TRANSFER_REVIEW",sender,transfer)
            return {"id":transfer,"sender":sender,"recipient":recipient,"cents":cents,"state":"REVIEW"}

    def check_review(self, sender, transfer, recipient, cents):
        """Read-only training comparison: never authorizes, debits or credits."""
        require_amount(cents)
        with self.db.transaction() as tx:
            r=tx.one("SELECT * FROM transfers WHERE id=? AND sender=?",(transfer,sender))
            if not r: raise BankError("Transfer not found",404)
            if r["state"]!="REVIEW" or r["expires"]<=now():
                raise BankError("Review is not active",409)
            matched = r["recipient"] == recipient and r["cents"] == cents
            return {"matches":matched,
                    "result":"REVIEW_MATCH" if matched else "REVIEW_MISMATCH_REJECTED",
                    "settled":False}

    def confirm(self, sender, transfer, pin):
        with self.db.transaction(write=True) as tx:
            r=tx.one("SELECT * FROM transfers WHERE id=? AND sender=?",(transfer,sender))
            if not r: raise BankError("Transfer not found",404)
            self.pin(tx,sender,pin)
            if r["state"]=="SETTLED": return {"id":transfer,"state":"SETTLED"}
            if r["expires"]<=now(): raise BankError("Review expired",409)
            if balance(tx,sender)<r["cents"]: raise BankError("Insufficient training funds",409)
            post(tx,transfer,"TRANSFER",{sender:-r["cents"],r["recipient"]:r["cents"]})
            tx.execute("UPDATE transfers SET state='SETTLED' WHERE id=?",(transfer,))
            audit(tx,"TRANSFER_SETTLED",sender,transfer)
            return {"id":transfer,"state":"SETTLED"}

    def reserve(self, account, cents, pin):
        require_amount(cents)
        with self.db.transaction(write=True) as tx:
            self.pin(tx,account,pin)
            if balance(tx,account)<cents: raise BankError("Insufficient training funds",409)
            w=uid(); code=token()
            post(tx,w,"ATM_RESERVE",{account:-cents,"ATM_ESCROW":cents})
            tx.execute("INSERT INTO withdrawals VALUES (?,?,?,?,?,?)",(w,account,cents,fingerprint(code),"RESERVED",now()+600))
            audit(tx,"ATM_RESERVED",account,w)
            return {"id":w,"code":code,"cents":cents,"expires_in":600}

    def cancel(self, account, withdrawal, pin):
        with self.db.transaction(write=True) as tx:
            self.pin(tx,account,pin)
            r=tx.one("SELECT * FROM withdrawals WHERE id=? AND account_id=?",(withdrawal,account))
            if not r: raise BankError("Withdrawal not found",404)
            if r["state"]!="RESERVED": raise BankError("Withdrawal is not reserved",409)
            post(tx,withdrawal+"-cancel","ATM_CANCEL",{"ATM_ESCROW":-r["cents"],account:r["cents"]})
            tx.execute("UPDATE withdrawals SET state='CANCELLED' WHERE id=?",(withdrawal,))
            audit(tx,"ATM_CANCELLED",account,withdrawal)
            return {"state":"CANCELLED"}

    def redeem(self, code):
        with self.db.transaction(write=True) as tx:
            r=tx.one("SELECT * FROM withdrawals WHERE code_hash=?",(fingerprint(code),))
            if not r: raise BankError("Voucher not found",404)
            if r["state"]!="RESERVED" or r["expires"]<=now(): raise BankError("Voucher not redeemable",409)
            post(tx,r["id"]+"-dispense","ATM_DISPENSE",{"ATM_ESCROW":-r["cents"],"ATM_DISPENSED":r["cents"]})
            tx.execute("UPDATE withdrawals SET state='DISPENSED' WHERE id=?",(r["id"],))
            audit(tx,"ATM_DISPENSED","VIRTUAL_KIOSK",r["id"])
            return {"state":"DISPENSED","training_cents":r["cents"],"receipt":r["id"]}
