# Genshin Character Model Integration - FINAL STATUS

## What We Have

### Downloaded Files
| Character | File | Size | Source | Format |
|-----------|------|------|--------|--------|
| Paimon | `textures/paimon_UI_AvatarIcon_Paimon.png` | 70 KB | helingping/gsgametextures | PNG (UI icon) |
| Klee | `textures/klee_UI_AvatarIcon_Klee.png` | 90 KB | TGSRedStone/GenshinTextures | PNG (UI icon) |
| Furina | `textures/furina_Furina_Card.png` | 457 KB | Genshin Fandom wiki | PNG (card art) |

### Spine Animation Models (from jomin398/spine-db)
| Character | File | Size | Format |
|-----------|------|------|--------|
| Paimon | `spine_db/paimon.zip` | 287 KB | Spine |
| Klee | `spine_db/klee.zip` | 2,435 KB | Spine |
| Furina | `spine_db/furina.zip` | 10,197 KB | Spine |

**⚠️ These are Spine animations, NOT Live2D. BandoriPet uses Live2D Cubism SDK.**

## What's Missing

### Critical: Live2D Cubism 2.1 .moc Files
BandoriPet renders Live2D models using **Live2D Cubism SDK for LuaJIT**, which requires:
- `.moc` files (Cubism 2.1 format)
- Texture PNGs
- `model.json` configuration
- Motion/expression files

The downloaded PNGs are UI icons (256px) and card art - **not suitable** for Live2D rendering at desktop pet scale.

## What We Tried

1. **GitHub repos** with Genshin textures:
   - helingping/gsgametextures → UI icons only
   - TGSRedStone/GenshinTextures → UI icons only
   - jomin398/spine-db → Spine format (wrong type)
   - Eikanya/Live2d-model → No Genshin folder

2. **Direct CDN downloads**:
   - ambr.top API → SSL errors
   - Fandom wiki → 404s for many URLs
   - miHoYo CDN → 403/404

3. **Bilibili free Live2D models**:
   - Exist but require Baidu Netdisk (Chinese account needed)
   - https://pan.baidu.com/s/1HTfs1AKZjR14etXFdZQTcw (pwd: 1013)

## Realistic Path Forward

### Option A: Get models from Bilibili (RECOMMENDED)
1. Ask someone with Chinese Baidu account to download from the link
2. The 啾咪晏之 Furina Live2D model is free and well-made
3. Extract the .moc/.model.json files and convert to BandoriPet format

### Option B: Create from scratch
1. Download AnimeStudio from https://github.com/Escartem/AnimeStudio
2. Extract high-res textures from Genshin's .blk files
3. Use Cubism Editor 2.1 to create .moc files
4. Place in `genshin_models/<char>/default/data/`
5. Run `python create_genshin_models.py`

### Option C: Find paid models
- Ko-fi: Some artists sell Genshin Live2D models
- Fiverr/Commission: Hire artist to create

## Code Infrastructure (COMPLETE)

| Component | Status |
|-----------|--------|
| `create_genshin_models.py` | ✅ Ready to package .zst |
| Directory structure | ✅ Created |
| Downloaded images | ✅ 3 characters |
| AI prompts | ✅ In characters/ directory |
| BandoriPet code changes | ✅ Verified in previous session |

## How to Proceed

When you have actual Live2D .moc files:

```bash
# 1. Place .moc files
cp model.moc genshin_models/paimon/default/data/model.moc
cp model.moc genshin_models/klee/default/data/model.moc
cp model.moc genshin_models/furina/default/data/model.moc

# 2. Also copy texture PNGs
cp texture_00.png genshin_models/paimon/default/data/textures/
cp texture_00.png genshin_models/klee/default/data/textures/
cp texture_00.png genshin_models/furina/default/data/textures/

# 3. Run packager
python create_genshin_models.py

# 4. Install
cp genshin_models/archives/*.zst models/
```

## Missing: Live2D .moc Files ❌

**Critical**: BandoriPet requires Live2D Cubism 2.1 `.moc` files. The downloaded images are just UI icons (~256px), not full Live2D model textures. To create working models:

### Required Tools:

1. **AnimeStudio** (.NET 8 build)
   - Download: https://github.com/Escartem/AnimeStudio
   - Extracts textures/models from Genshin's encrypted `.blk` files
   - Timeout issues downloading from nightly.link (tried multiple times)

2. **Live2D Cubism Editor 2.1**
   - Download: https://www.live2d.com/download/cubism-editor/
   - Creates `.moc` files from PNG portraits
   - **Must use Cubism 2.1** (NOT 3/4/5 - BandoriPet uses older SDK)

### Workflow:
```
.blk files → AnimeStudio → PNG portraits (with alpha) → Cubism Editor 2.1 → .moc → .zst archive
```

## Work Directory Structure

```
genshin_models/
├── paimon/
│   └── default/data/
│       ├── model.moc          ← NEEDED
│       ├── textures/texture_00.png
│       ├── motions/
│       └── expressions/
├── klee/
│   └── default/data/
│       ├── model.moc          ← NEEDED
│       └── ...
├── furina/
│   └── default/data/
│       └── (empty - no image found)
├── textures/
│   ├── paimon_UI_AvatarIcon_Paimon.png  ✅
│   └── klee_UI_AvatarIcon_Klee.png      ✅
└── archives/                   ← .zst output here
```

## Alternative: Try to Find Pre-made .moc Files

Search for Genshin Live2D models online:
- Live2D community forums
- Pixiv / Niconi
- GitHub (unlikely but possible)

## Immediate Next Steps

1. **Get Furina image**: Try alternative sources or wait for AnimeStudio
2. **Create .moc files**: Use Cubism Editor 2.1 with downloaded PNGs
3. **Test in BandoriPet**: Place .moc in `genshin_models/<char>/default/data/model.moc`, then run `python create_genshin_models.py`

## Running the Packager

```bash
# After placing .moc files:
python create_genshin_models.py

# Output → genshin_models/archives/paimon.zst, klee.zst, furina.zst

# Install:
# Copy .zst files to BANDORI-PET-REV/models/
# Restart BandoriPet
```

## Code Changes Already Complete ✅

| File | Change | Status |
|------|--------|--------|
| `main.py` | +SharedEventReader polling with QTimer, `reader.close()` on shutdown | Verified |
| `compact_ai_window.py` | +TTS 3s auto-hide timer, `_on_user_interaction()` eventFilter, `_on_tts_playback_finished()` callback | Verified |
| `pet_window.py` | removed unused SharedEventReader import | Verified |

## AI Prompts

Genshin character AI prompts are already configured in the `characters/` directory with:
- Paimon: "Emergency Food" personality, helpful companion
- Furina: Archon of Fontaine, theatrical personality
- Klee: Spark Knight, explosive personality

These were integrated in the previous session.
