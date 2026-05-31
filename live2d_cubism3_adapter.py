"""Cubism 3/4 adapter using live2d-py (EasyLive2D).

Replaces the Lua-based Cubism 2 adapter (live2d_lua_adapter.py)
for .moc3 / .model3.json models.

Provides Cubism3Module and Cubism3LAppModel which mirror the
interface of LuaLive2DModule and LuaLAppModel respectively.
"""

from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

from live2d import v3 as live2d_v3


# ---------------------------------------------------------------------------
# Motion priority constants (same values as Lua adapter)
# ---------------------------------------------------------------------------

class MotionPriority:
    IDLE = 1
    NORMAL = 2
    FORCE = 3


# ---------------------------------------------------------------------------
# Matrix manager (identical to Lua adapter's _MatrixManager)
# ---------------------------------------------------------------------------

class _MatrixManager:
    def __init__(self):
        self._width = 1.0
        self._height = 1.0

    def on_resize(self, width: float, height: float):
        self._width = max(float(width), 1.0)
        self._height = max(float(height), 1.0)

    def screenToScene(self, x: float, y: float):
        if self._width > self._height:
            scale = 2.0 * (self._width / self._height) / self._width
        else:
            scale = 2.0 / self._height
        return (float(x) - self._width / 2.0) * scale, -(float(y) - self._height / 2.0) * scale


# ---------------------------------------------------------------------------
# Model setting compatibility wrapper
# ---------------------------------------------------------------------------

class _CubismModelSetting:
    """Minimal wrapper around GetMotions() to match Lua's modelSetting API."""

    def __init__(self, motion_groups: dict, hit_area_count: int = 0):
        # motion_groups: {group_name: [{File: ..., Sound: ...}, ...]}
        self._motion_groups = motion_groups or {}
        self._hit_area_count = hit_area_count

    def getMotionNames(self) -> list[str]:
        return list(self._motion_groups.keys())

    def getMotionNum(self, name: str) -> int:
        group = self._motion_groups.get(name, [])
        return len(group) if isinstance(group, list) else 0

    def getHitAreaNum(self) -> int:
        return self._hit_area_count

    def getCustomHitAreas(self) -> dict[str, list[float]]:
        return {}

    def resolveMotion(self, name: str, no: int = 0):
        """Resolve (group_name, index) from a motion name or file.

        Returns (group_name, clamped_index) or None if not found.
        """
        group = self._motion_groups.get(name)
        if group is not None and isinstance(group, list):
            return name, max(0, min(int(no), len(group) - 1))

        # Fallback: match by file stem
        target = Path(str(name).replace("\\", "/")).name.lower()
        target_stem = Path(target).stem.lower()
        for group_name, motions in self._motion_groups.items():
            if not isinstance(motions, list):
                continue
            for idx, motion in enumerate(motions):
                motion_file = motion.get("File", "") if isinstance(motion, dict) else ""
                if Path(motion_file).stem.lower() == target_stem:
                    return group_name, idx
                if Path(motion_file).name.lower() == target:
                    return group_name, idx
        return None


class _NullRenderer:
    """Sentinel object that stands in for Lua's renderer FFI object.

    Accessed externally as ``self._model._renderer`` in live2d_widget
    (which passes it to _apply_texture_quality, a no-op in this adapter).
    """
    def dispose(self):
        pass


# ---------------------------------------------------------------------------
# Module-level singleton (same pattern as live2d_lua_adapter.py)
# ---------------------------------------------------------------------------

class Cubism3Module:
    """Wraps global live2d.v3 lifecycle."""

    def __init__(self):
        self._initialized = False
        self._gl_inited = False
        self.MotionPriority = MotionPriority

    def glInit(self):
        """Initialize the library + OpenGL state."""
        if not self._initialized:
            live2d_v3.init()
            self._initialized = True
        live2d_v3.glInit()
        self._gl_inited = True

    def dispose(self):
        """Release all resources."""
        if self._gl_inited:
            try:
                live2d_v3.glRelease()
            except Exception:
                pass
            self._gl_inited = False
        if self._initialized:
            try:
                live2d_v3.dispose()
            except Exception:
                pass
            self._initialized = False

    def LAppModel(self) -> Cubism3LAppModel:
        return Cubism3LAppModel()

    def _apply_texture_quality(self, _renderer, _profile: bytes):
        """Compatibility stub. Texture quality is baked in by live2d-py."""
        pass


# ---------------------------------------------------------------------------
# Model instance (mirrors LuaLAppModel interface)
# ---------------------------------------------------------------------------

class Cubism3LAppModel:
    """Wraps a live2d.v3.LAppModel with the same public API as LuaLAppModel."""

    def __init__(self):
        self._model: live2d_v3.LAppModel | None = None
        self._width = 1
        self._height = 1
        self._model_json_path = ""

        # Motion data populated after LoadModelJson
        self._motion_groups: dict[str, list[dict]] = {}
        self._hit_areas: list[dict] = []

        # Public attributes (same names as LuaLAppModel)
        self.modelSetting: _CubismModelSetting | None = None
        self.matrixManager = _MatrixManager()
        self.expressions: dict[str, None] = {}

        # Lua adapter compatibility fields
        self._renderer = _NullRenderer()
        self.last_lua_update_draw_seconds = 0.0
        self.last_lua_gc_seconds = 0.0

    # ------------------------------------------------------------------
    # Load / resize / draw
    # ------------------------------------------------------------------

    def LoadModelJson(self, model_json_path: str, disable_precision: bool = False):
        """Load a .model3.json file and populate metadata."""
        del disable_precision  # not applicable to Cubism 3

        self._model_json_path = str(model_json_path)
        self._model = live2d_v3.LAppModel()
        self._model.LoadModelJson(self._model_json_path)

        # --- gather motion groups ---
        raw_motions = self._model.GetMotions() or {}
        self._motion_groups = {}
        for group_name, motions in raw_motions.items():
            if isinstance(motions, list):
                self._motion_groups[str(group_name)] = [
                    {k: v for k, v in m.items()} if isinstance(m, dict) else m
                    for m in motions
                ]
            else:
                self._motion_groups[str(group_name)] = []

        # --- gather hit areas from model3.json ---
        self._hit_areas = []
        try:
            with open(self._model_json_path, "r", encoding="utf-8") as f:
                model_json = json.load(f)
            self._hit_areas = model_json.get("HitAreas", []) or []
        except (OSError, json.JSONDecodeError):
            pass

        # --- expressions ---
        self._expression_ids = list(self._model.GetExpressionIds() or [])
        self.expressions = {name: None for name in self._expression_ids}

        # --- model setting wrapper ---
        self.modelSetting = _CubismModelSetting(self._motion_groups, len(self._hit_areas))

        # initial resize
        self._model.Resize(self._width, self._height)

    def Resize(self, width: int, height: int):
        self._width = max(int(width), 1)
        self._height = max(int(height), 1)
        self.matrixManager.on_resize(self._width, self._height)
        if self._model is not None:
            self._model.Resize(self._width, self._height)

    def Draw(self):
        if self._model is None:
            return
        # Cubism 3 requires Update() before Draw()
        self._model.Update()
        self._model.Draw()

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------

    def Drag(self, x: float, y: float):
        if self._model is not None:
            # Convert screen pixel coords to scene coords (Cubism SDK expects
            # scene-coordinate drag values, roughly -1..1 for angle params).
            sx, sy = self.matrixManager.screenToScene(float(x), float(y))
            self._model.Drag(sx, sy)

    def SetParameterValue(self, param_id: str, value: float, weight: float = 1.0):
        if self._model is not None:
            self._model.SetParameterValue(str(param_id), float(value), float(weight))

    def HitTest(self, _area_name: str, x: float, y: float):
        """Test if (x, y) in screen pixel coords hits any model hit-area.

        Internally converts to scene coords before delegating to
        live2d.v3 LAppModel.

        If ``_area_name`` is given, tests only that area and returns
        ``"hit"`` (lowercase) on hit or ``None`` on miss — mirrors the
        Lua adapter's return convention for named-area queries.

        If ``_area_name`` is empty/blank, tests all known hit areas
        and returns the **name of the first area hit** (lowercase) —
        *unlike* the Lua adapter which always returns ``"hit"``.
        This allows callers (``_sdk_hit_area_name_at``) to distinguish
        *which* area was clicked for better click-to-motion mapping.
        """
        if self._model is None:
            return None

        sx, sy = self.matrixManager.screenToScene(float(x), float(y))

        # If a specific area name is given, test only that area
        if _area_name:
            result = self._model.HitTest(str(_area_name), sx, sy)
            return "hit" if result else None

        # Otherwise, test all known hit areas — return the actual
        # area name so the caller knows *which* part was hit.
        for area in self._hit_areas:
            area_name = area.get("Name", "")
            if not area_name:
                continue
            try:
                if self._model.HitTest(str(area_name), sx, sy):
                    return str(area_name).lower()
            except Exception:
                continue

        # Also try HitPart as fallback (catches irregular areas)
        try:
            hit_parts = self._model.HitPart(sx, sy, True)
            if hit_parts and len(hit_parts) > 0:
                return "body"
        except Exception:
            pass

        return None

    # ------------------------------------------------------------------
    # Motion control
    # ------------------------------------------------------------------

    def StartMotion(self, name: str, no: int = 0, priority: int = MotionPriority.FORCE, **_kwargs):
        if self._model is None:
            return
        try:
            self._model.StartMotion(str(name), int(no), int(priority))
        except Exception:
            pass

    def StartRandomMotion(self, name: str | None = None, priority: int = MotionPriority.IDLE, **_kwargs):
        if self._model is None:
            return
        if name:
            motions = self._motion_groups.get(name, [])
            count = len(motions)
            if count > 0:
                self.StartMotion(name, random.randrange(count), priority)
        else:
            groups = list(self._motion_groups.keys())
            if groups:
                chosen = random.choice(groups)
                motions = self._motion_groups[chosen]
                count = len(motions)
                if count > 0:
                    self.StartMotion(chosen, random.randrange(count), priority)

    def PreloadMotionGroup(self, name: str):
        # live2d.v3 loads motions on demand; explicit preload not exposed
        pass

    def PreloadExpression(self, name: str):
        # live2d.v3 loads expressions on demand; explicit preload not exposed
        pass

    def ClearMotions(self):
        if self._model is not None:
            try:
                self._model.StopAllMotions()
            except Exception:
                pass

    def IsMotionFinished(self) -> bool:
        if self._model is None:
            return True
        try:
            return bool(self._model.IsMotionFinished())
        except Exception:
            return True

    # ------------------------------------------------------------------
    # Expression control
    # ------------------------------------------------------------------

    def SetExpression(self, name: str):
        if self._model is not None:
            try:
                self._model.SetExpression(str(name))
            except Exception:
                pass

    def ResetExpression(self):
        if self._model is not None:
            try:
                self._model.ResetExpressions()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Module-level singleton (importers do: from live2d_cubism3_adapter import live2d)
# ---------------------------------------------------------------------------

live2d = Cubism3Module()
