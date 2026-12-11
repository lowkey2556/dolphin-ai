---
doc_id: SMS-ESE-03
title: Atmosphere (Gas) Testing Procedure for Enclosed Spaces
tags: [enclosed_space, gas_testing]
revision: "SAMPLE 0.1"
---

# SAMPLE, not a company SMS

**SMS-ESE-03 Atmosphere (Gas) Testing Procedure for Enclosed Spaces**

This is a sample document written for the Dolphin agent builder demo. It is based on IMO resolution MSC.581(110), section 7 and appendix 2. It is not a company Safety Management System document and must not be used on board.

## 1 Purpose

1.1 This procedure explains how to test the atmosphere of an enclosed space before and during entry, and how to judge the readings.

## 2 Instruments

2.1 Choose gas detection equipment suited to the cargo carried now and before, using the shipper's declaration, Safety Data Sheets and the relevant IMO codes (MSC.581(110) annex para 7.1).

2.2 Instruments, including CO₂ detectors, must work correctly in an oxygen-depleted atmosphere (para 7.1).

2.3 The ship carries at least two sets of gas detection equipment as required by SOLAS regulation XI-1/7 (para 7.3). Ships whose cargo can give off hazardous vapours, and whose crew regularly enter cargo spaces, carry two additional sets (para 7.3).

2.4 Use only certified, calibrated instruments, and follow the maker's instructions (para 7.2). Calibration and bump-test interval: TODO-VERIFY (follow the maker's instructions and the company's planned maintenance system).

2.5 Only persons trained in the instrument may carry out tests (para 7.2).

## 3 Before testing

3.1 Complete the risk assessment for the space. It decides which toxic gases must be tested (para 7.4, 7.7).

3.2 Stop ventilation and let conditions settle before testing, so readings are accurate (para 7.6). As a guide, stop ventilation for about 10 minutes before the pre-entry test (appendix 2 note 2).

## 4 How to test

4.1 Test from outside the space where possible, using sampling hoses or fixed sampling lines to reach remote areas (para 7.3).

4.2 Test at as many levels and areas as needed to allow for gas layering (stratification) and to get a representative sample (para 7.2). Take samples through as many openings as possible (appendix 2 note 2).

4.3 Remember that oxygen-deficient pockets may remain behind structure, cargo, residues or coatings even after a satisfactory test, especially where ventilation flow is blocked (para 7.8).

4.4 Testing for oxygen or flammable gas does not show whether toxic gas is present, and toxic gas testing does not show oxygen or flammability. Test for each separately (para 7.7).

## 5 Acceptance criteria

5.1 After the risk assessment, steady readings of all of the following are required before entry (para 7.4). The approved values are held in rule set `ese_atmosphere_v1`; this table is for reference.

| Gas | Required reading | Source |
| --- | --- | --- |
| Oxygen | 20.9% by volume | para 7.4.1 |
| Carbon dioxide | less than 0.5% by volume (5,000 ppm) | para 7.4.2 |
| Flammable gas | less than 1% of LFL, where the risk assessment finds potential for flammable gas | para 7.4.3 |
| Toxic gases and vapours (e.g. H₂S, CO) | less than 50% of the occupational exposure limit (OEL) | para 7.4.4 |

5.2 National requirements may differ from these values (note to para 7.4).

5.3 OEL values used on this ship: hydrogen sulphide 5 ppm and carbon monoxide 20 ppm, both 8-hour time-weighted averages from UK HSE EH40/2005, Fourth Edition 2020, Table 1. Entry is therefore allowed only below 2.5 ppm H₂S and below 10 ppm CO. MSC.581(110) para 7.7 refers to OELs "given in accepted national or international standards". Flag state or company rules may name a different source; if so, theirs applies.

5.4 If the oxygen reading is below 20.9%, or any flammable or toxic gas is present even at low levels, treat the space as unsafe and follow section 7 of SMS-ESE-01 (para 6.5.3).

## 6 If the readings fail

6.1 Do not enter. Ventilate further, wait a suitable interval, then retest (para 7.5).

6.2 Allow entry only when all criteria in section 5 are met (para 7.5).

6.3 If the atmosphere stays unsafe, follow SMS-ESE-01 section 7.

## 7 Testing during entry

7.1 Test frequently while the space is occupied (para 8.1). Each entrant wears a calibrated personal gas detector for oxygen, carbon dioxide, flammable gas, toxic gases including carbon monoxide, and any other gas from the risk assessment (para 8.2).

7.2 Retest and record before re-entry after every break (para 8.3).

7.3 Increase the testing frequency when conditions change (para 8.4). Retest interval during entry: TODO-VERIFY (set by the risk assessment; MSC.581(110) gives no fixed interval).

7.4 If any reading moves outside the criteria, everyone leaves the space at once and the permit is void.

## 8 Recording

8.1 Record each reading with the time, location in the space, and the name of the tester on the permit (SMS-ESE-02 section 4).
