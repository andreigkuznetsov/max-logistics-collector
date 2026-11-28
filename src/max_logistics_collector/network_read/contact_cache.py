"""Read only the requested senders from the current MAX account's local cache."""

_CACHE = r"""async ([viewer, senders]) => {
    const account = new RegExp('^max-db-[0-9]+-' + viewer + '$');
    const databases = (await indexedDB.databases()).filter(x => account.test(x.name));
    if (databases.length !== 1) return [];
    const {name, version} = databases[0];
    const db = await new Promise((resolve, reject) => {
        const r = indexedDB.open(name, version);
        r.onsuccess = () => resolve(r.result);
        r.onerror = () => reject(r.error);
        r.onblocked = () => reject(new Error('contact_cache_blocked'));
        r.onupgradeneeded = () => r.transaction.abort();
    });
    try {
        if (!db.objectStoreNames.contains('contacts')) return [];
        return await new Promise((resolve, reject) => {
            const t = db.transaction('contacts', 'readonly');
            const store = t.objectStore('contacts');
            if (JSON.stringify(store.keyPath) !== '["revision","id"]' || !store.indexNames.contains('id')) {
                resolve([]);
                return;
            }
            const index = store.index('id'), answers = new Map();
            t.oncomplete = () => resolve(senders.flatMap(id => {
                const rows = answers.get(id) ?? [];
                if (rows.length !== 1) return [];
                const {id: key, model} = rows[0];
                if (!model || String(key) !== id || String(model.id) !== id || !Array.isArray(model.names)) return [];
                return [{id, status: model.status, accountStatus: model.accountStatus,
                         flags: typeof model.flags === 'bigint' ? Number(model.flags) : model.flags,
                         names: model.names.map(n => ({type: n?.type, firstName: n?.firstName, lastName: n?.lastName}))}];
            }));
            t.onerror = () => reject(t.error);
            t.onabort = () => reject(t.error);
            for (const id of senders) {
                const keys = Number.isSafeInteger(Number(id)) ? [id, Number(id)] : [id];
                for (const key of keys) {
                    const r = index.getAll(key, 2);
                    r.onsuccess = () => answers.set(id, [...(answers.get(id) ?? []), ...r.result]);
                }
            }
        });
    } finally { db.close(); }
}"""


def read_cached_names(page, viewer, senders, *, timeout_ms):
    # Browser evaluates only on the authenticated site and reads no cookies or other stores.
    if not (0<timeout_ms<=1000) or len(senders)>256 or not senders or viewer<=0:
        return {}
    read="(args) => Promise.race([("+_CACHE+")(args), new Promise((_, reject) => "
    read+="setTimeout(() => reject(new Error('contact_cache_timeout')), args[2]))])"
    rows=page.evaluate(read,[str(viewer), [str(sender) for sender in senders],timeout_ms])
    return {int(row['id']):row for row in rows}
