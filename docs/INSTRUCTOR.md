# Instructor guide (keep separate from student distribution)

## Recommended teaching sequence
1. Build a debug APK; distribute it and the case archive to student groups, not backend source until Part D.
2. Run a local Compose instance per group (or individual VM) with the default fictional credentials. If using one shared machine, reset between groups because the balances are persistent.
3. Verify an ordinary transfer and virtual voucher before class. Show the difference between a legitimate transaction and an archived abnormal ledger.
4. Have students solve the incident without assuming that an authenticated/authorized operation is financially valid.
5. Reveal source code, run tests, grade the additional regression test.

## Answer key
- Application ID: edu.securebank.lab; min SDK 26; Android INTERNET permission; emulator host 10.0.2.2.
- Opening case total: 110,000 hundredths (1,100 TC), closing 160,000 hundredths (1,600 TC).
- First unbalanced event: T-701 legacy settlement, +50,000 hundredths (500 TC); recipient credit exists but the corresponding CASE-A debit is absent.
- W-812 reservation moves 500 TC from CASE-B to escrow. Dispensing moves it from escrow to ATM_DISPENSED; these individual events balance.
- The archive demonstrates a 500 TC discrepancy and 500 TC of simulated credits dispensed. It is not proof of a particular attacker behavior, implementation defect, or entry mechanism; the historical record is intentionally incomplete.
- Authentication identifies an actor; authorization grants scoped permission; conservation and atomicity are separate business invariants.
- A normal 50 TC live transfer leaves Alice with 950 TC and Bob with 150 TC; a subsequent 20 TC reservation leaves Alice with 930 TC. Redeeming it changes escrow and dispensed totals, not Alice's balance again.
- Bank.post verifies entries sum to zero. Database.transaction commits or rolls back all writes together. The mutex row serializes writes, preventing concurrent overspend in this teaching implementation. Transfers use frozen server-side details; confirmation is idempotent after successful settlement; virtual voucher redemption is single-use. Expired unused vouchers can be cancelled and returned.

## Important limitations
This is not a live exploitation target. Historical defective fixtures are immutable and cannot be loaded into the production-like ledger. Do not add public port bindings or connect to any real bank/ATM/payment service. This keeps the emphasis on forensic analysis, secure implementation and regression testing. Deliberate simplifications are listed in README. Account passwords and PINs are publicly known fictional class credentials; never reuse them. Local cleartext HTTP exists solely for emulator convenience; teach TLS separately. The PIN is not an independent second factor.
