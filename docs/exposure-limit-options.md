# Exposure-limit source for H₂S and CO: options

11 Dec 2026, Person A. **Decided 11 Dec 2026 (Person B): option A, EH40 2020, 8-hour TWA.** Applied in `rules/ese_atmosphere_v1.yaml` v0.2.0-draft.

## Why this is needed

MSC.581(110) annex para 7.4.4 requires toxic gases to read **less than 50 % of the occupational exposure limit (OEL)**. Para 7.7 refers to OELs in "accepted national or international standards". The resolution does not name a source. Until we choose one, `rules/ese_atmosphere_v1.yaml` has no H₂S or CO limit, so every ESE run ends in **NO-GO**.

## The options

Every value below was read from the named document or page on 11 Dec 2026. *Not verified* means the source could not be read; no value was filled in from memory.

| Source | H₂S long-term | H₂S short-term | CO long-term | CO short-term | Entry limit at 50 % of long-term (H₂S / CO) |
| --- | --- | --- | --- | --- | --- |
| **UK HSE EH40/2005, Fourth Edition 2020**, Table 1 | 5 ppm (8-h TWA) | 10 ppm (15 min) | 20 ppm (8-h TWA) | 100 ppm (15 min) | **< 2.5 ppm / < 10 ppm** |
| **ACGIH TLV**, as quoted by OSHA (chemicaldata/652, updated 1 Nov 2024) | 1 ppm (8-h TWA) | 5 ppm (STEL) | *not verified* (ACGIH booklet is paid) | *not verified* | < 0.5 ppm / ? |
| **NIOSH REL**, Pocket Guide (reviewed 30 Oct 2019) | none (ceiling only) | 10 ppm (10-min ceiling) | 35 ppm (TWA, up to 10 h) | 200 ppm (ceiling) | no TWA to halve / < 17.5 ppm |
| **US OSHA PEL**, shipyard 29 CFR 1915.1000 (H₂S); general industry 29 CFR 1910.1000 (CO) | 10 ppm (8-h TWA) | — | 50 ppm (8-h TWA) | — | < 5 ppm / < 25 ppm |
| **EU IOELV**, Directives 2009/161/EU (H₂S) and (EU) 2017/164 (CO) | *not verified* | *not verified* | *not verified* | *not verified* | — |

Notes:
- **EH40:** the CO row also lists 30 ppm / 200 ppm, but only for "underground mining & tunnelling industries ONLY until 21/8/23". That doesn't apply to ships. Read from the HSE PDF (61 pages, file dated 16 Jan 2020).
- **OSHA:** the general-industry H₂S limit is a 20 ppm ceiling with a 50 ppm peak, not a TWA. The 10 ppm TWA above is the shipyard and construction limit.
- **MSC.581(110) appendix 5** gives a 35 ppm "workplace exposure limit" for CO but names no source. This matches the NIOSH REL. It is background information, not a limit the resolution sets.
- **EUR-Lex** returned empty pages for both directives. They should be checked in a browser if we consider this option.

## Comparison

| | EH40 2020 | ACGIH | NIOSH | OSHA |
| --- | --- | --- | --- | --- |
| Covers both gases, fully verified | ✅ | ❌ CO not verified | ❌ no H₂S TWA | ✅, but from two different tables |
| One named document and edition | ✅ | ✅ (paid booklet) | ✅ | ✅ |
| Free to read and cite | ✅ | ❌ | ✅ | ✅ |
| Strictness (lower = stricter) | middle | strictest | — | loosest |
| Legal status | UK law (COSHH) | recommendation | recommendation | US law |

## Recommendation

**Use UK HSE EH40/2005 (Fourth Edition 2020), 8-hour TWA, for both gases.** Entry would then be allowed below **2.5 ppm H₂S** and **10 ppm CO**.

- It is the only option where both values come from one free, primary document that we checked line by line.
- It is a binding national standard, which fits para 7.7's "accepted national or international standards".
- ACGIH is stricter for H₂S (entry below 0.5 ppm), but its CO value can't be verified without the paid booklet. Also, 0.5 ppm may be close to the resolution of a typical portable H₂S sensor (to check with the ship's meters).

## Points for the team to decide

1. **The source:** EH40 2020 as recommended, or another option?
2. **Which averaging period to halve.** The pre-entry test is a spot reading, so 50 % of the 8-hour TWA is the stricter reading of 7.4.4. The alternative, 50 % of the short-term limit, gives 5 ppm H₂S and 50 ppm CO. Recommendation: the TWA.
3. **Flag state and company rules come first.** MSC.581(110) notes that national requirements may differ. A real company SMS may already name a source, in which case its value replaces this one. For the demo, the docs stay marked SAMPLE.
4. **Who approves the rule set.** `approved_by` is still empty, so the rule set stays `draft` until someone signs it off.

## If EH40 2020 is chosen, the rule-set change

```yaml
  - id: h2s_below_half_oel
    ...
    oel:
      value: 5
      basis: 8-hour TWA
      source: "UK HSE EH40/2005 Workplace exposure limits, Fourth Edition 2020, Table 1 (hydrogen sulphide, CAS 7783-06-4)"
  - id: co_below_half_oel
    ...
    oel:
      value: 20
      basis: 8-hour TWA
      source: "UK HSE EH40/2005 Workplace exposure limits, Fourth Edition 2020, Table 1 (carbon monoxide, CAS 630-08-0)"
```

The existing tests then need one update: `test_real_rule_set_fails_toxic_gases_until_oel_chosen` becomes a check that the real rule set gives GO for clean readings. The sample docs' TODO-VERIFY lines for these two values would also be updated.

## Sources

- UK HSE, EH40/2005 Workplace exposure limits, Fourth Edition 2020: https://www.hse.gov.uk/pubns/priced/eh40.pdf
- OSHA Occupational Chemical Database, hydrogen sulfide: https://www.osha.gov/chemicaldata/652; carbon monoxide: https://www.osha.gov/chemicaldata/462
- OSHA, Hydrogen sulfide standards: https://www.osha.gov/hydrogen-sulfide/standards
- NIOSH Pocket Guide, hydrogen sulfide: https://www.cdc.gov/niosh/npg/npgd0337.html; carbon monoxide: https://www.cdc.gov/niosh/npg/npgd0105.html
- IMO resolution MSC.581(110), annex paras 7.4.4 and 7.7, appendix 5
