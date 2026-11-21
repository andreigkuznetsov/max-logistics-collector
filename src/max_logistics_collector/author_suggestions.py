"""Names for manual-entry hints only; never writes authors or changes identity."""
UNKNOWN_AUTHOR_NAMES=frozenset(('автор неизвестен','неизвестный автор','автор не установлен',
    'автор: не установлен','автор не определён','автор не определен','неизвестно','unknown','unknown author'))


def unique_author_names(values):
    names={}
    for raw in values:
        if not isinstance(raw,str):continue
        name=' '.join(raw.split())
        folded=name.casefold()
        if not name or folded in UNKNOWN_AUTHOR_NAMES:continue
        # Stable representative independent of SQL order; preserve the name's case.
        if folded not in names or name<names[folded]:names[folded]=name
    return tuple(names[key] for key in sorted(names))
