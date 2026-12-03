| Contract | Fixture | Term | Orders (orig + amend) | Lines | Subs | Assets | Excluded renewals | Flags |
|---|---|---|---|---|---|---|---|---|
| #00000119 | TODAY K01 ANNUAL | 2026-12-03..2027-12-02 | 1 + 0 | 1 | 1 | 0 | 0 |  |
| #00000120 | TODAY K06 BUNDLE-NESTED | 2026-12-03..2027-12-02 | 1 + 0 | 4 | 1 | 3 | 0 | D-118 line |
| #00000121 | TODAY K02 MONTHLY | 2026-12-03..2027-12-02 | 1 + 0 | 1 | 1 | 0 | 0 |  |
| #00000122 | TODAY K04 MIXED | 2026-12-03..2027-12-02 | 1 + 0 | 2 | 1 | 1 | 0 | D-118 line |
| #00000123 | TODAY K05 BUNDLE-MIXED | 2026-12-03..2027-12-02 | 1 + 0 | 3 | 2 | 1 | 0 | D-118 line |
| #00000124 | TODAY K07 AMEND-UP | 2026-12-03..2027-12-02 | 1 + 0 | 1 | 1 | 0 | 0 |  |
| #00000125 | K08 AMEND-DOWN | 2026-01-01..2026-12-31 | 1 + 1 | 2 | 2 | 0 | 0 |  |
| #00000126 | K05 BUNDLE-MIXED | 2026-01-01..2026-12-31 | 1 + 0 | 3 | 2 | 1 | 0 | D-118 line |
| #00000127 | K06 BUNDLE-NESTED | 2026-01-01..2026-12-31 | 1 + 0 | 4 | 1 | 3 | 0 | D-118 line |
| #00000128 | K01 ANNUAL | 2026-01-01..2026-12-31 | 1 + 0 | 1 | 1 | 0 | 0 |  |
| #00000129 | K02 MONTHLY | 2026-01-01..2026-12-31 | 1 + 0 | 1 | 1 | 0 | 0 |  |
| #00000130 | K04 MIXED | 2026-01-01..2026-12-31 | 1 + 0 | 2 | 1 | 1 | 0 | D-118 line |
| #00000131 | K07 AMEND-UP | 2026-01-01..2026-12-31 | 1 + 1 | 2 | 2 | 0 | 0 |  |
| #00000132 | K09 AMEND-NEW | 2026-01-01..2026-12-31 | 1 + 1 | 3 | 2 | 1 | 0 | D-118 line |
| #00000133 | K10 CANCEL | 2026-01-01..2026-12-31 | 1 + 1 | 3 | 2 | 1 | 0 | D-118 line |
| #00000134 | K11 RENEWAL | 2025-12-01..2026-11-30 | 1 + 0 | 1 | 1 | 0 | 1 |  |
| #00000135 | K12 SHARED | 2026-01-01..2026-12-31 | 1 + 0 | 2 | 1 | 0 | 0 | SHARED_ORDER #00000138 |
| #00000136 | K12 SHARED | 2026-01-01..2026-06-30 | 1 + 0 | 2 | 1 | 0 | 0 | SHARED_ORDER #00000138 |
| #00000137 | K11 RENEWAL-Q | 2026-12-01..2027-11-30 | 1 + 0 | 1 | 1 | 0 | 0 |  |
# Contract lineage profile (2026-12-03 10:52)

## Contract #00000119 `800dN00000WophhQAB` MIGTEST P23 TODAY K01 ANNUAL
2026-12-03 .. 2027-12-02, Draft. SBQQ__Quote__c = Q-00674 (Quote); SBQQ__Order__c = #00000120; RenewalQuoted = False
```
ORIGINAL quote Q-00674 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000120 New Activated eff=2026-12-03 total=900 contracted=True
  |    +-- 802dN00000F0m0n P-CPQ-SUB qty=10 @90 total=900 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000Mp68O asset=-
SUB SUB-0000002 P-CPQ-SUB qty=10 2026-12-03..2027-12-02 line=802dN00000F0m0n (ok) 
```

## Contract #00000120 `800dN00000WophiQAB` MIGTEST P23 TODAY K06 BUNDLE-NESTED
2026-12-03 .. 2027-12-02, Draft. SBQQ__Quote__c = Q-00679 (Quote); SBQQ__Order__c = #00000121; RenewalQuoted = False
```
ORIGINAL quote Q-00679 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000121 New Activated eff=2026-12-03 total=1300 contracted=True
  |    +-- 802dN00000F0m0o MIG19C-KIT qty=2 @500 total=1000 2026-12-03..2027-12-02 [no-contract] action=New sub=- asset=02idN000004fSSf
  |    +-- 802dN00000F0m0p MIG19C-CONTROLLER qty=2 @0 total=0 2026-12-03..2027-12-02 [no-contract] action=New sub=- asset=02idN000004fSSg parent=802dN00000F0m0o
  |    +-- 802dN00000F0m0q MIG19C-MODULE qty=4 @50 total=200 2026-12-03..2027-12-02 [no-contract] action=New sub=- asset=02idN000004fSSh parent=802dN00000F0m0p
  |    +-- 802dN00000F0m0r P-CPQ-SUB qty=1 @100 total=100 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000Mp68P asset=-
SUB SUB-0000003 P-CPQ-SUB qty=1 2026-12-03..2027-12-02 line=802dN00000F0m0r (ok) 
ASSET 02idN000004fSSf MIG19C-KIT qty=2 line=802dN00000F0m0o 
ASSET 02idN000004fSSg MIG19C-CONTROLLER qty=2 line=802dN00000F0m0p requiredByAsset=02idN000004fSSf
ASSET 02idN000004fSSh MIG19C-MODULE qty=4 line=802dN00000F0m0q requiredByAsset=02idN000004fSSg
```

## Contract #00000121 `800dN00000WovLdQAJ` MIGTEST P23 TODAY K02 MONTHLY
2026-12-03 .. 2027-12-02, Draft. SBQQ__Quote__c = Q-00675 (Quote); SBQQ__Order__c = #00000122; RenewalQuoted = False
```
ORIGINAL quote Q-00675 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000122 New Activated eff=2026-12-03 total=600 contracted=True
  |    +-- 802dN00000F0m7F MIG23-SUB-M qty=5 @120 total=600 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000Mp7Nl asset=-
SUB SUB-0000004 MIG23-SUB-M qty=5 2026-12-03..2027-12-02 line=802dN00000F0m7F (ok) 
```

## Contract #00000122 `800dN00000WowBFQAZ` MIGTEST P23 TODAY K04 MIXED
2026-12-03 .. 2027-12-02, Draft. SBQQ__Quote__c = Q-00677 (Quote); SBQQ__Order__c = #00000124; RenewalQuoted = False
```
ORIGINAL quote Q-00677 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000124 New Activated eff=2026-12-03 total=1000 contracted=True
  |    +-- 802dN00000F0mDh P-CPQ-SUB qty=5 @100 total=500 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000Mp7PN asset=-
  |    +-- 802dN00000F0mDi P-CPQ-ONE qty=1 @500 total=500 2026-12-03..2027-12-02 [no-contract] action=New sub=- asset=02idN000004fSZ7
SUB SUB-0000005 P-CPQ-SUB qty=5 2026-12-03..2027-12-02 line=802dN00000F0mDh (ok) 
ASSET 02idN000004fSZ7 P-CPQ-ONE qty=1 line=802dN00000F0mDi 
```

## Contract #00000123 `800dN00000Wp2zpQAB` MIGTEST P23 TODAY K05 BUNDLE-MIXED
2026-12-03 .. 2027-12-02, Draft. SBQQ__Quote__c = Q-00678 (Quote); SBQQ__Order__c = #00000125; RenewalQuoted = False
```
ORIGINAL quote Q-00678 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000125 New Activated eff=2026-12-03 total=1800 contracted=True
  |    +-- 802dN00000F0mGv MIG23-SUITE qty=1 @1000 total=1000 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000MpAFB asset=-
  |    +-- 802dN00000F0mGw MIG23-LIC qty=5 @100 total=500 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000MpAFC asset=- parent=802dN00000F0mGv
  |    +-- 802dN00000F0mGx MIG23-DEV qty=1 @300 total=300 2026-12-03..2027-12-02 [no-contract] action=New sub=- asset=02idN000004fTgT parent=802dN00000F0mGv
SUB SUB-0000006 MIG23-SUITE qty=1 2026-12-03..2027-12-02 line=802dN00000F0mGv (ok) 
SUB SUB-0000007 MIG23-LIC qty=5 2026-12-03..2027-12-02 line=802dN00000F0mGw (ok) requiredBy=a1BdN00000MpAFB
ASSET 02idN000004fTgT MIG23-DEV qty=1 line=802dN00000F0mGx requiredBySub=a1BdN00000MpAFB
```

## Contract #00000124 `800dN00000Wp34gQAB` MIGTEST P23 TODAY K07 AMEND-UP
2026-12-03 .. 2027-12-02, Draft. SBQQ__Quote__c = Q-00680 (Quote); SBQQ__Order__c = #00000126; RenewalQuoted = False
```
ORIGINAL quote Q-00680 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000126 New Activated eff=2026-12-03 total=1000 contracted=True
  |    +-- 802dN00000F0oNZ P-CPQ-SUB qty=10 @100 total=1000 2026-12-03..2027-12-02 [C] action=New sub=a1BdN00000MpAGn asset=-
SUB SUB-0000008 P-CPQ-SUB qty=10 2026-12-03..2027-12-02 line=802dN00000F0oNZ (ok) 
```

## Contract #00000125 `800dN00000Wp0EuQAJ` MIGTEST P23 K08 AMEND-DOWN
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00681 (Quote); SBQQ__Order__c = #00000140; RenewalQuoted = False
```
ORIGINAL quote Q-00681 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000127 New Activated eff=2026-01-01 total=1000 contracted=True
  |    +-- 802dN00000F0oc5 P-CPQ-SUB qty=10 @100 total=1000 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpAn3 asset=-
AMENDMENT quote Q-00694 type=Amendment status=Draft ordered=True start=2026-07-01
  +-- Order #00000140 Amendment Activated eff=2026-07-01 total=-150 contracted=True
  |    +-- 802dN00000F0q61 P-CPQ-SUB qty=-3 @50 total=-150 2026-07-01..2026-12-31 [C] action=Quantity Decrease sub=a1BdN00000MpDGH asset=- revises=802dN00000F0oc5
SUB SUB-0000009 P-CPQ-SUB qty=10 2026-01-01..2026-12-31 line=802dN00000F0oc5 (ok) 
SUB SUB-0000023 P-CPQ-SUB qty=-3 2026-07-01..2026-12-31 line=802dN00000F0q61 (ok) revises=a1BdN00000MpAn3
```

## Contract #00000126 `800dN00000Wp0EvQAJ` MIGTEST P23 K05 BUNDLE-MIXED
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00690 (Quote); SBQQ__Order__c = #00000128; RenewalQuoted = False
```
ORIGINAL quote Q-00690 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000128 New Activated eff=2026-01-01 total=1800 contracted=True
  |    +-- 802dN00000F0oc6 MIG23-SUITE qty=1 @1000 total=1000 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpAn4 asset=-
  |    +-- 802dN00000F0oc7 MIG23-LIC qty=5 @100 total=500 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpAn5 asset=- parent=802dN00000F0oc6
  |    +-- 802dN00000F0oc8 MIG23-DEV qty=1 @300 total=300 2026-01-01.. [no-contract] action=New sub=- asset=02idN000004fTmv parent=802dN00000F0oc6
SUB SUB-0000010 MIG23-SUITE qty=1 2026-01-01..2026-12-31 line=802dN00000F0oc6 (ok) 
SUB SUB-0000011 MIG23-LIC qty=5 2026-01-01..2026-12-31 line=802dN00000F0oc7 (ok) requiredBy=a1BdN00000MpAn4
ASSET 02idN000004fTmv MIG23-DEV qty=1 line=802dN00000F0oc8 requiredBySub=a1BdN00000MpAn4
```

## Contract #00000127 `800dN00000Wp0EwQAJ` MIGTEST P23 K06 BUNDLE-NESTED
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00691 (Quote); SBQQ__Order__c = #00000129; RenewalQuoted = False
```
ORIGINAL quote Q-00691 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000129 New Activated eff=2026-01-01 total=1300 contracted=True
  |    +-- 802dN00000F0oc9 MIG19C-KIT qty=2 @500 total=1000 2026-01-01.. [no-contract] action=New sub=- asset=02idN000004fTmw
  |    +-- 802dN00000F0ocA MIG19C-CONTROLLER qty=2 @0 total=0 2026-01-01.. [no-contract] action=New sub=- asset=02idN000004fTmx parent=802dN00000F0oc9
  |    +-- 802dN00000F0ocB MIG19C-MODULE qty=4 @50 total=200 2026-01-01.. [no-contract] action=New sub=- asset=02idN000004fTmy parent=802dN00000F0ocA
  |    +-- 802dN00000F0ocC P-CPQ-SUB qty=1 @100 total=100 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpAn6 asset=-
SUB SUB-0000012 P-CPQ-SUB qty=1 2026-01-01..2026-12-31 line=802dN00000F0ocC (ok) 
ASSET 02idN000004fTmw MIG19C-KIT qty=2 line=802dN00000F0oc9 
ASSET 02idN000004fTmx MIG19C-CONTROLLER qty=2 line=802dN00000F0ocA requiredByAsset=02idN000004fTmw
ASSET 02idN000004fTmy MIG19C-MODULE qty=4 line=802dN00000F0ocB requiredByAsset=02idN000004fTmx
```

## Contract #00000128 `800dN00000Wp3sfQAB` MIGTEST P23 K01 ANNUAL
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00686 (Quote); SBQQ__Order__c = #00000130; RenewalQuoted = False
```
ORIGINAL quote Q-00686 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000130 New Activated eff=2026-01-01 total=900 contracted=True
  |    +-- 802dN00000F0ofJ P-CPQ-SUB qty=10 @90 total=900 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpAof asset=-
SUB SUB-0000013 P-CPQ-SUB qty=10 2026-01-01..2026-12-31 line=802dN00000F0ofJ (ok) 
```

## Contract #00000129 `800dN00000WopcrQAB` MIGTEST P23 K02 MONTHLY
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00687 (Quote); SBQQ__Order__c = #00000131; RenewalQuoted = False
```
ORIGINAL quote Q-00687 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000131 New Activated eff=2026-01-01 total=600 contracted=True
  |    +-- 802dN00000F0otp MIG23-SUB-M qty=5 @120 total=600 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpAqH asset=-
SUB SUB-0000014 MIG23-SUB-M qty=5 2026-01-01..2026-12-31 line=802dN00000F0otp (ok) 
```

## Contract #00000130 `800dN00000Wp4vBQAR` MIGTEST P23 K04 MIXED
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00689 (Quote); SBQQ__Order__c = #00000133; RenewalQuoted = False
```
ORIGINAL quote Q-00689 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000133 New Activated eff=2026-01-01 total=1000 contracted=True
  |    +-- 802dN00000F0p6j P-CPQ-SUB qty=5 @100 total=500 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpBET asset=-
  |    +-- 802dN00000F0p6k P-CPQ-ONE qty=1 @500 total=500 2026-01-01.. [no-contract] action=New sub=- asset=02idN000004fTzp
SUB SUB-0000015 P-CPQ-SUB qty=5 2026-01-01..2026-12-31 line=802dN00000F0p6j (ok) 
ASSET 02idN000004fTzp P-CPQ-ONE qty=1 line=802dN00000F0p6k 
```

## Contract #00000131 `800dN00000Wp5JNQAZ` MIGTEST P23 K07 AMEND-UP
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00692 (Quote); SBQQ__Order__c = #00000139; RenewalQuoted = False
```
ORIGINAL quote Q-00692 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000134 New Activated eff=2026-01-01 total=1000 contracted=True
  |    +-- 802dN00000F0pLF P-CPQ-SUB qty=10 @100 total=1000 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpC8v asset=-
AMENDMENT quote Q-00693 type=Amendment status=Draft ordered=True start=2026-07-01
  +-- Order #00000139 Amendment Activated eff=2026-07-01 total=250 contracted=True
  |    +-- 802dN00000F0mKA P-CPQ-SUB qty=5 @50 total=250 2026-07-01..2026-12-31 [C] action=Quantity Increase sub=a1BdN00000MpDD3 asset=- revises=802dN00000F0pLF
SUB SUB-0000016 P-CPQ-SUB qty=10 2026-01-01..2026-12-31 line=802dN00000F0pLF (ok) 
SUB SUB-0000022 P-CPQ-SUB qty=5 2026-07-01..2026-12-31 line=802dN00000F0mKA (ok) revises=a1BdN00000MpC8v
```

## Contract #00000132 `800dN00000Wp5UfQAJ` MIGTEST P23 K09 AMEND-NEW
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00682 (Quote); SBQQ__Order__c = #00000141; RenewalQuoted = False
```
ORIGINAL quote Q-00682 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000135 New Activated eff=2026-01-01 total=500 contracted=True
  |    +-- 802dN00000F0pOT P-CPQ-SUB qty=5 @100 total=500 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpCGz asset=-
AMENDMENT quote Q-00695 type=Amendment status=Draft ordered=True start=2026-07-01
  +-- Order #00000141 Amendment Activated eff=2026-07-01 total=600 contracted=True
  |    +-- 802dN00000F0qKX MIG19C-SUB qty=2 @50 total=100 2026-07-01..2026-12-31 [C] action=New sub=a1BdN00000MpDjJ asset=-
  |    +-- 802dN00000F0qKY P-CPQ-ONE qty=1 @500 total=500 2026-07-01..2026-12-31 [no-contract] action=New sub=- asset=02idN000004fUFx
SUB SUB-0000017 P-CPQ-SUB qty=5 2026-01-01..2026-12-31 line=802dN00000F0pOT (ok) 
SUB SUB-0000024 MIG19C-SUB qty=2 2026-07-01..2026-12-31 line=802dN00000F0qKX (ok) 
ASSET 02idN000004fUFx P-CPQ-ONE qty=1 line=802dN00000F0qKY 
```

## Contract #00000133 `800dN00000Wp5hZQAR` MIGTEST P23 K10 CANCEL
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00683 (Quote); SBQQ__Order__c = #00000142; RenewalQuoted = False
```
ORIGINAL quote Q-00683 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000136 New Activated eff=2026-01-01 total=1000 contracted=True
  |    +-- 802dN00000F0pUv P-CPQ-SUB qty=5 @100 total=500 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpCQf asset=-
  |    +-- 802dN00000F0pUw P-CPQ-ONE qty=1 @500 total=500 2026-01-01.. [no-contract] action=New sub=- asset=02idN000004fU4f
AMENDMENT quote Q-00696 type=Amendment status=Draft ordered=True start=2026-09-01
  +-- Order #00000142 Amendment Activated eff=2026-09-01 total=-166.65 contracted=True
  |    +-- 802dN00000F0qUD P-CPQ-SUB qty=-5 @33.33 total=-166.65 2026-09-01..2026-12-31 [C] action=Cancel sub=a1BdN00000MpDmX asset=- revises=802dN00000F0pUv
SUB SUB-0000018 P-CPQ-SUB qty=5 2026-01-01..2026-12-31 line=802dN00000F0pUv (ok) terminated=2026-08-31
SUB SUB-0000025 P-CPQ-SUB qty=-5 2026-09-01..2026-12-31 line=802dN00000F0qUD (ok) revises=a1BdN00000MpCQf terminated=2026-08-31
ASSET 02idN000004fU4f P-CPQ-ONE qty=1 line=802dN00000F0pUw 
```

## Contract #00000134 `800dN00000Wp5srQAB` MIGTEST P23 K11 RENEWAL
2025-12-01 .. 2026-11-30, Draft. SBQQ__Quote__c = Q-00684 (Quote); SBQQ__Order__c = #00000137; RenewalQuoted = True
```
ORIGINAL quote Q-00684 type=Quote status=Draft ordered=True start=2025-12-01
  +-- Order #00000137 New Activated eff=2025-12-01 total=300 contracted=True
  |    +-- 802dN00000F0pcz P-CPQ-SUB qty=3 @100 total=300 2025-12-01..2026-11-30 [C] action=New sub=a1BdN00000MpCSH asset=-
EXCLUDED renewal quote Q-00697 ordered=True
SUB SUB-0000019 P-CPQ-SUB qty=3 2025-12-01..2026-11-30 line=802dN00000F0pcz (ok) 
```

## Contract #00000135 `800dN00000Wp68zQAB` MIGTEST P23 K12 SHARED
2026-01-01 .. 2026-12-31, Draft. SBQQ__Quote__c = Q-00685 (Quote); SBQQ__Order__c = #00000138; RenewalQuoted = False
```
ORIGINAL quote Q-00685 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000138 New Activated eff=2026-01-01 total=300 contracted=True
  |    +-- 802dN00000F0php P-CPQ-SUB qty=2 @100 total=200 2026-01-01..2026-12-31 [C] action=New sub=a1BdN00000MpCVV asset=-
  |    +-- 802dN00000F0phq MIG19C-SUB qty=2 @50 total=100 2026-01-01..2026-06-30 [OTHER:800dN00000Wp690] action=New sub=a1BdN00000MpCVW asset=-
SUB SUB-0000020 P-CPQ-SUB qty=2 2026-01-01..2026-12-31 line=802dN00000F0php (ok) 
```

## Contract #00000136 `800dN00000Wp690QAB` MIGTEST P23 K12 SHARED
2026-01-01 .. 2026-06-30, Draft. SBQQ__Quote__c = Q-00685 (Quote); SBQQ__Order__c = #00000138; RenewalQuoted = False
```
ORIGINAL quote Q-00685 type=Quote status=Draft ordered=True start=2026-01-01
  +-- Order #00000138 New Activated eff=2026-01-01 total=300 contracted=True
  |    +-- 802dN00000F0php P-CPQ-SUB qty=2 @100 total=200 2026-01-01..2026-12-31 [OTHER:800dN00000Wp68z] action=New sub=a1BdN00000MpCVV asset=-
  |    +-- 802dN00000F0phq MIG19C-SUB qty=2 @50 total=100 2026-01-01..2026-06-30 [C] action=New sub=a1BdN00000MpCVW asset=-
SUB SUB-0000021 MIG19C-SUB qty=2 2026-01-01..2026-06-30 line=802dN00000F0phq (ok) 
```

## Contract #00000137 `800dN00000Wp7D8QAJ` MIGTEST P23 K11 RENEWAL-Q
2026-12-01 .. 2027-11-30, Draft. SBQQ__Quote__c = Q-00697 (Renewal); SBQQ__Order__c = #00000143; RenewalQuoted = False
```
ORIGINAL quote Q-00697 type=Renewal status=Draft ordered=True start=2026-12-01
  +-- Order #00000143 Renewal Activated eff=2026-12-01 total=300 contracted=True
  |    +-- 802dN00000F0pmg P-CPQ-SUB qty=3 @100 total=300 2026-12-01..2027-11-30 [C] action=Renew sub=a1BdN00000MpEM1 asset=- revises=802dN00000F0pcz
SUB SUB-0000026 P-CPQ-SUB qty=3 2026-12-01..2027-11-30 line=802dN00000F0pmg (ok) 
```
