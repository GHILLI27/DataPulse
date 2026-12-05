# படி 2: Demo contract-ஐ Studio-வில் சோதித்தல்

இந்த contract-ஐ இங்கே நான் local-ஆகச் சோதித்துவிட்டேன் (18 tests தேறின). ஆனால் **உண்மையான Studio-வில் இன்னும் ஓடவில்லை**. அதைச் செய்வதுதான் இந்தப் படி.

## முன்தயாரிப்பு
1. `contracts/datapulse.py` முழுவதையும் Studio-வில் ஒட்டவும். முதல் இரண்டு வரிகளை (`# v0.2.16` மற்றும் `Depends`) மாற்ற வேண்டாம். அவை உங்கள் HireProof-இல் வேலை செய்த அதே வரிகள். உங்கள் Studio version வேறாக இருந்தால் மட்டும் அங்குள்ள வரிகளை வைக்கவும்.
2. Deploy செய்யும்போது இந்த 6 மதிப்புகளைக் கொடுக்கவும்:
   `"demo", 120, 1, 25, 0, 60`
3. `demo/stale.json` கோப்பை உங்கள் GitHub repo-வில் போட்டு, raw URL-ஐ எடுக்கவும்:
   `https://raw.githubusercontent.com/<உங்கள் பெயர்>/<repo>/main/demo/stale.json`

## Studio-வில் 2 account தேவை
Audit செய்பவர் provider-ஆக இருக்கக்கூடாது. அதனால் Studio-வின் account dropdown-இல் **Account A (provider)** மற்றும் **Account B (auditor)** என்று இரண்டையும் மாற்றி மாற்றிப் பயன்படுத்தவும்.

## சோதனைகள் (வரிசையாக)
| # | யார் | என்ன செய்வது | எதிர்பார்ப்பு |
|---|---|---|---|
| T2 | A | `register_feed` (value = 1 GEN): name `Missing`, url = இல்லாத பக்கம், field `last_updated`, cadence `86400`. பிறகு `activate_feed("F1")` | `get_feed("F1")`-இல் status **PENDING** |
| T1 | A | `register_feed`: name `Live repo`, url `https://api.github.com/repos/python/cpython`, field `pushed_at`, cadence `604800`. பிறகு `activate_feed("F2")` | status **ACTIVE** |
| T3 | B | `audit("F2")` | `get_audit("A1")`-இல் result **FRESH** |
| T4 | A | `register_feed`: url = உங்கள் `stale.json` raw URL, field `last_updated`, cadence `86400`. `activate_feed("F3")` | **ACTIVE** |
| T4 | B | `audit("F3")` | result **STALE**, penalty > 0. `get_credit(B-address)` > 0 |
| T5 | B | 1 நிமிடம் கழித்து மீண்டும் `audit("F3")` | result STALE, **penalty "0"** |
| T6 | A | `demo/owner.json`-இல் உங்கள் wallet address-ஐ (சிறிய எழுத்தில்) போட்டு GitHub-இல் ஏற்றவும். அந்த URL-க்கு ஒரு feed பதிவு செய்து `verify_owner` | `owner_verified` **true** |

## ஒவ்வொரு சோதனைக்கும் எனக்குச் சொல்ல வேண்டியவை
- Transaction நிலை: Accepted/Finalized அல்லது Failed
- `get_feed` அல்லது `get_audit` வெளியீடு
- பிழை இருந்தால் அதை அப்படியே ஒட்டவும்

## எச்சரிக்கைகள்
- **T1/T3 தோற்கலாம்.** GitHub API-க்கு rate limit உண்டு. தோற்றால், அது தோல்வியல்ல, முக்கியமான தகவல். வேறு fresh source தேடுவோம்.
- **Raw GitHub JSON-ஐ validators படிக்க முடியுமா** என்பது இன்னும் தெரியாது. T4 அதையும் சோதிக்கும்.
- Studio-வில் transaction நேரம் வேறாக இருக்கலாம். T5-இல் "Audited a moment ago" பிழை வந்தால் 1 நிமிடம் காத்திருந்து மீண்டும் செய்யவும்.
