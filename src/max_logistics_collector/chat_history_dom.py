"""Область видимой истории MAX для входа и пассивного сетевого чтения."""

LEGACY_TIMELINE = '.scrollListScrollable:has(.messageWrapper)'
TIMELINE = (
    'main .openedChat .history .windowChatScrollListScrollable:visible'
    ':has(.windowChatScrollListContent .messageWrapper:visible)'
)


def login_timeline(selector):
    # В поставленных профилях сохранён прежний контракт. Не меняем файл
    # пользователя и не заменяем произвольные пользовательские селекторы.
    return TIMELINE if selector == LEGACY_TIMELINE else selector
