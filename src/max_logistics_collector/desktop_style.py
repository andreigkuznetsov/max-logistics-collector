"""Shared presentation for application buttons, inherited by owned Qt dialogs."""

BUTTON_FRAME = 'border:1px solid #a7acb3;border-radius:3px;padding:3px 8px;background:#f4f4f4;'
BUTTON_STYLE = (
    'QPushButton {' + BUTTON_FRAME + 'color:#183541;}'
    'QPushButton:hover:enabled {background:#e6eef7;}'
    'QPushButton:pressed:enabled {background:#d6e4f3;}'
    'QPushButton:default {border-color:#5b7896;}'
    'QPushButton:focus:enabled {border:2px solid #2563eb;padding:2px 7px;}'
    'QPushButton:disabled {color:#888;background:#eee;border:1px solid #ccc;}'
)
