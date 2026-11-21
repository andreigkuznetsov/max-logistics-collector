"""Missing-name semantics and manual-entry hints; never rewrites stored names."""
UNKNOWN_AUTHOR_NAMES=frozenset(('автор неизвестен','неизвестный автор','автор не установлен',
    'автор: не установлен','не установлен','автор: неизвестен','автор: автор неизвестен','автор не определён','автор не определен','неизвестно','unknown','unknown author'))


def author_name_or_none(value):
    """Treat legacy placeholders as absence; keep real names and raw DB intact."""
    if not isinstance(value,str):return None
    normalized=' '.join(value.split())
    if not normalized or normalized.casefold() in UNKNOWN_AUTHOR_NAMES:return None
    return value


def unique_author_names(values):
    names={}
    for raw in values:
        if author_name_or_none(raw) is None:continue
        name=' '.join(raw.split())
        folded=name.casefold()
        # Stable representative independent of SQL order; preserve the name's case.
        if folded not in names or name<names[folded]:names[folded]=name
    return tuple(names[key] for key in sorted(names))
