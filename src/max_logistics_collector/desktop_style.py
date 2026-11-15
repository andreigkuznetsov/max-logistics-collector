"""Shared, font-aware controls inherited by application-owned Qt dialogs.

Qt stylesheet pixels are logical pixels. Only the content minimum is bounded;
the font's size hint can grow, including after a Windows/font scale change.
"""

CONTROL_CONTENT_MIN = 16
CONTROL_PADDING_Y = 9
CONTROL_PADDING_X = 8
CONTROL_FRAME = (
    f'min-height:{CONTROL_CONTENT_MIN}px;border:1px solid #a7acb3;'
    f'border-radius:3px;padding:{CONTROL_PADDING_Y}px {CONTROL_PADDING_X}px;'
)
BUTTON_FRAME = CONTROL_FRAME + 'background:#f4f4f4;'
BUTTON_STYLE = (
    'QPushButton {' + BUTTON_FRAME + 'color:#183541;}'
    'QPushButton:hover:enabled {background:#e6eef7;}'
    'QPushButton:pressed:enabled {background:#d6e4f3;}'
    'QPushButton:default {border-color:#5b7896;}'
    f'QPushButton:focus:enabled {{border:2px solid #2563eb;padding:{CONTROL_PADDING_Y-1}px {CONTROL_PADDING_X-1}px;}}'
    'QPushButton:disabled {color:#888;background:#eee;border:1px solid #ccc;}'
)

CONTROL_STYLE = BUTTON_STYLE + (
    # Qt editors include a two-pixel vertical text inset in sizeHint; compensate
    # for it so their effective inset and outer height match a push button.
    'QLineEdit,QComboBox,QAbstractSpinBox {' + CONTROL_FRAME +
    f'min-height:{CONTROL_CONTENT_MIN+2}px;'
    f'padding-top:{CONTROL_PADDING_Y-1}px;padding-bottom:{CONTROL_PADDING_Y-1}px;'
    'background:white;color:#183541;}'
    'QLineEdit:focus,QComboBox:focus,QAbstractSpinBox:focus {border-color:#2563eb;}'
    'QLineEdit:disabled,QComboBox:disabled,QAbstractSpinBox:disabled {color:#888;background:#eee;border-color:#ccc;}'
    # Embedded editors use the outer control's frame and padding only once.
    'QComboBox QLineEdit,QAbstractSpinBox QLineEdit {min-height:0;padding:0;border:0;border-radius:0;background:transparent;}'
)
