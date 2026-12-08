"""
A hand-written scene that uses the action grammar (video/motions.py), to check the animation without spending any
Gemini quota or narration (modal_app.py motion_demo: silent audio, fixed timings, objects already in the library;
things not in the library show their fallback icon).
"""
BEATS = [
    {"say": "A satellite circles the Earth.", "do": [
        {"backdrop": "space"},
        {"add": "earth", "thing": "planet earth", "icon": "globe", "label": "Earth", "size": "big"},
        {"add": "sat", "thing": "satellite", "icon": "satellite", "label": "Satellite", "enter": "left"},
        {"orbit": "sat", "around": "earth", "turns": 1, "at": 0.3, "dur": 0.7}]},
    {"say": "It skims the thin top of the atmosphere and breathes it in.", "do": [
        {"absorb": "sat", "stuff": "air", "side": "right"},
        {"glow": "sat", "color": "#7ff3ff", "at": 0.5}]},
    {"say": "Its engine turns that air into thrust and pushes it forward.", "do": [
        {"remove": "earth"},
        {"emit": "sat", "stuff": "light", "dir": "left", "color": "#7ff3ff"},
        {"fly": "sat", "dir": "right", "stuff": "light", "color": "#7ff3ff", "at": 0.45}]},
    {"say": "Old satellites burn through their fuel tank and die.", "do": [
        {"add": "tank", "thing": "fuel tank", "icon": "battery", "label": "Fuel", "enter": "right"},
        {"fill": "tank", "level": 0.9, "color": "#ffbe3d", "dur": 0.2},
        {"drain": "tank", "at": 0.35},
        {"emit": "tank", "stuff": "smoke", "at": 0.7}]},
    {"say": "Meanwhile a rocket blasts off with a fresh one.", "do": [
        {"add": "rocket", "thing": "rocket", "icon": "rocket", "label": "Rocket", "enter": "bottom"},
        {"launch": "rocket", "at": 0.35}]},
]
SECONDS = 3.4                                         # each sentence's length in the demo (no narration)
