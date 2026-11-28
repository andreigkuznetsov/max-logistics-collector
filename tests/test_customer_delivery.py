"""Archive boundary checks use memory only; no private input or filesystem cleanup."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
import zipfile

import pytest

spec=importlib.util.spec_from_file_location('customer_delivery',Path(__file__).parents[1]/'tools/customer_delivery.py')
delivery=importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery)

class CustomerArchiveTest(unittest.TestCase):
    def archive(self,*,extra=None,alter_hash=False,link=False):
        files={n:b'fixture' for n in delivery.REQUIRED}
        entries={n:{'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()} for n,data in files.items()}
        if alter_hash:entries['store/messages.sqlite3']['sha256']='0'*64
        manifest=dict(format=1,kind='max-portable-history',files=entries)
        memory=io.BytesIO()
        with zipfile.ZipFile(memory,'w') as z:
            z.writestr('MANIFEST.json',json.dumps(manifest))
            for n,data in files.items():
                info=zipfile.ZipInfo(n)
                if link and n=='store/messages.sqlite3':info.create_system=3;info.external_attr=0o120777<<16
                z.writestr(info,data)
            if extra is not None:z.writestr(extra,b'unknown')
        memory.seek(0)
        return zipfile.ZipFile(memory)

    def test_exact_members_and_checksums(self):
        with self.archive() as z:self.assertEqual(delivery.validate_archive(z)['kind'],'max-portable-history')
    def test_unknown_file_is_not_silently_extracted(self):
        with self.archive(extra='profile/Cookies') as z:
            with self.assertRaises(ValueError):delivery.validate_archive(z)
    def test_windows_case_collision(self):
        with self.archive(extra='STORE/messages.sqlite3') as z:
            with self.assertRaises(ValueError):delivery.validate_archive(z)
    def test_bad_checksum(self):
        with self.archive(alter_hash=True) as z:
            with self.assertRaises(ValueError):delivery.validate_archive(z)
    def test_symlink(self):
        with self.archive(link=True) as z:
            with self.assertRaises(ValueError):delivery.validate_archive(z)
    def test_traversal_and_windows_devices(self):
        for name in ['reserves/../x.json','/reserves/x.json','reserves\\x.json','reserves/C:/x.json','reserves/CON.json','reserves/AUX/x.json','reserves/a./x.json','reserves//x.json','reserves/./x.json','journal/x.json:stream']:
            with self.subTest(name=name):self.assertFalse(delivery.safe_member(name))
    def test_authorization_and_database_outside_contract(self):
        for name in ['profile/Cookies','settings/config.json','reserves/token.txt','store/other.sqlite3','MANIFEST.json']:
            with self.subTest(name=name):self.assertFalse(delivery.safe_member(name))
    def test_known_private_reserves_and_safe_journal(self):
        for name in ['reserves/storage/snapshot/database.sqlite3','reserves/storage/index.json','journal/lock.bin','journal/owner.json','journal/slot-0.jsonl']:
            with self.subTest(name=name):self.assertTrue(delivery.safe_member(name))
    def test_expansion_limit_checked_before_read(self):
        with self.archive() as z:
            z.getinfo('store/messages.sqlite3').file_size=delivery.MAX_BYTES+1
            with self.assertRaises(ValueError):delivery.validate_archive(z)

def test_checksum_reports_missing_malformed_and_mismatched_inputs(tmp_path):
    import pytest

    archive = tmp_path / 'test history.zip'
    sidecar = archive.with_suffix('.zip.sha256')
    for payload, expected in (
        (None, 'checksum_missing'), (b'', 'checksum_format'),
        (b'\\xff', 'checksum_format'),
        (b'0' * 64, 'archive_missing'),
    ):
        if payload is not None:
            sidecar.write_bytes(payload)
        with pytest.raises(delivery.HistoryImportError) as error:
            delivery.checked_archive_digest(archive)
        assert error.value.code == expected
    archive.write_bytes(b'fixture')
    with pytest.raises(delivery.HistoryImportError) as error:
        delivery.checked_archive_digest(archive)
    assert error.value.code == 'checksum_mismatch'
    sidecar.write_text(delivery.digest(archive) + ' *' + archive.name + '\n', encoding='utf8')
    assert delivery.checked_archive_digest(archive) == delivery.digest(archive)


def test_import_report_keeps_nested_error_codes_without_private_details():
    try:
        try:
            raise PermissionError(13, 'private file name or contents')
        except PermissionError:
            raise RuntimeError('private wrapping error') from None
    except RuntimeError as error:
        report = delivery.import_error_report(error)
    assert report['code'] == 'access_denied'
    assert report['errors'][1]['errno'] == 13
    assert 'private file name' not in json.dumps(report)
    assert 'private wrapping error' not in json.dumps(report)


def test_import_rejects_unsupported_zip_version_as_invalid_archive(tmp_path):
    import os
    import pytest
    if os.name != 'nt':
        pytest.skip('Windows private storage')
    archive = tmp_path / 'unsupported.zip'
    with zipfile.ZipFile(archive, 'w') as handle:
        handle.writestr('MANIFEST.json', '{}')
    raw = bytearray(archive.read_bytes())
    central = raw.index(zipfile.stringCentralDir)
    raw[central + 6] = zipfile.MAX_EXTRACT_VERSION + 1
    archive.write_bytes(raw)
    archive.with_suffix('.zip.sha256').write_text(delivery.digest(archive), encoding='utf8')
    client = tmp_path / 'client'
    with pytest.raises(delivery.HistoryImportError) as error:
        delivery.restore_history(archive, client, client / 'temporary')
    assert error.value.code == 'archive_invalid'
    assert not (client / 'current.json').exists()


def test_second_import_preserves_connected_pointer_and_does_not_open_archive(tmp_path):
    import pytest

    client = tmp_path/'client'
    client.mkdir()
    pointer = client/'current.json'
    pointer.write_bytes(b'existing pointer')
    with pytest.raises(delivery.HistoryImportError) as error:
        delivery.restore_history(tmp_path/'missing.zip', client, client/'temporary')
    assert error.value.code == 'history_already_connected'
    assert pointer.read_bytes() == b'existing pointer'
    assert not (client/'temporary').exists()


def test_import_holds_verified_archive_against_external_write(tmp_path, monkeypatch):
    import os
    import pytest
    from max_logistics_collector import desktop_workspace

    if os.name != 'nt':
        pytest.skip('Windows private storage')

    archive = tmp_path / 'history.zip'
    def fixture(tag):
        memory = io.BytesIO()
        files = {name: tag for name in delivery.REQUIRED}
        entries = {name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                   for name, data in files.items()}
        with zipfile.ZipFile(memory, 'w') as handle:
            handle.writestr('MANIFEST.json', json.dumps(dict(format=1, kind='max-portable-history', files=entries)))
            for name, data in files.items():
                handle.writestr(name, data)
        return memory.getvalue()

    archive.write_bytes(fixture(b'a'))
    archive.with_suffix('.zip.sha256').write_text(delivery.digest(archive), encoding='utf8')
    original_check = delivery.checked_archive_digest

    def mutate_after_check(*args, **kwargs):
        expected = original_check(*args, **kwargs)
        with pytest.raises(PermissionError):
            archive.write_bytes(fixture(b'b'))
        return expected

    class EndOfArchiveCheck(Exception):
        pass

    def check_staged_data(source, target):
        assert source.read_bytes() == b'a'
        raise EndOfArchiveCheck

    monkeypatch.setattr(delivery, 'checked_archive_digest', mutate_after_check)
    monkeypatch.setattr(desktop_workspace, 'create_copy', check_staged_data)
    client = tmp_path / 'client'
    with pytest.raises(EndOfArchiveCheck):
        delivery.restore_history(archive, client, client / 'temporary')
    assert not (client / 'current.json').exists()
    with archive.open('r+b'):
        with pytest.raises(delivery.HistoryImportError) as error:
            delivery.restore_history(archive, client, client / 'temporary')
    assert error.value.code == 'archive_busy'


if __name__=='__main__':unittest.main()


def test_new_history_opens_with_empty_profile_and_two_copies(tmp_path):
    import json
    from max_logistics_collector.collection_workflow import CollectionSession
    from max_logistics_collector.desktop_workspace import DesktopSession
    parent=tmp_path/'new'
    saved=delivery.initialize_history(parent,parent/'temporary')
    assert delivery.load_current(parent)==saved
    pointer=parent/'current.json'
    before=pointer.read_bytes()
    data=json.loads(before)
    assert not list((Path(data['browser'])/'browser-profile').iterdir())
    assert not (saved/'refresh-source.json').exists()
    with DesktopSession(saved) as session:
        assert session.schema_version==11
        assert not session.store.list_message_keys()
        state=CollectionSession(session.store).backup_status(read_only=True)
        assert (state.state,state.verified_copies)==('ready',2)
    with pytest.raises(delivery.HistoryImportError,match='История уже подключена'):
        delivery.initialize_history(parent,parent/'temporary')
    assert pointer.read_bytes()==before


def test_configure_rejects_missing_title_and_allows_retry(tmp_path):
    parent = tmp_path/'new'
    saved = delivery.initialize_history(parent, parent/'temporary')
    settings = tmp_path/'settings'
    settings.mkdir()
    config = settings/'config.json'
    config.write_text(json.dumps(dict(chat_url='https://web.max.ru/test', chat_id='42',
        chat_title='Fixture', dom_contract='dom-contract.json', ui_offset='+03:00')), encoding='utf8')
    contract = json.loads((Path(__file__).parent/'fixtures/e1-dom-contract.synthetic.json').read_bytes())
    target = settings/'dom-contract.json'
    target.write_text(json.dumps(dict(contract, chat_title=None)), encoding='utf8')
    with pytest.raises(ValueError, match='селектор'):
        delivery.configure_chat(saved, config, tmp_path)
    assert not (saved/'refresh-source.json').exists()
    target.write_text(json.dumps(contract), encoding='utf8')
    delivery.configure_chat(saved, config, tmp_path)
    from max_logistics_collector.desktop_login import login_settings
    assert login_settings(saved)[2].chat_title == '#chat-title'


@pytest.fixture(scope='module')
def history_database(tmp_path_factory):
    exporter = tmp_path_factory.mktemp('exporter')/'history'
    return delivery.initialize_history(exporter, exporter/'temporary')/'messages.sqlite3'


def write_history_archive(path, database, *, counter, with_chat_title=True):
    contract = json.loads((Path(__file__).parent/'fixtures/e1-dom-contract.synthetic.json').read_bytes())
    if not with_chat_title:
        contract['chat_title'] = None
    config = dict(chat_url='https://web.max.ru/test', chat_id='42', chat_title='Fixture',
                  dom_contract='dom-contract.json', ui_offset='+03:00')
    files = {'store/messages.sqlite3': database.read_bytes(),
             'settings/chat.json': json.dumps(config).encode(),
             'settings/dom-contract.json': json.dumps(contract).encode()}
    manifest = dict(format=1, kind='max-portable-history',
                    tables=delivery.fingerprints(database),
                    files={name: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                           for name, data in files.items()},
                    **counter)
    with zipfile.ZipFile(path, 'x') as out:
        out.writestr('MANIFEST.json', json.dumps(manifest))
        for name, data in files.items():
            out.writestr(name, data)
    path.with_suffix('.zip.sha256').write_text(delivery.digest(path), encoding='ascii')


@pytest.mark.parametrize('counter', [
    {'messages': 919}, {'messages': False}, {'messages': 0.0},
    {'messages': '0'}, {'messages': None}, {},
], ids=['mismatch', 'boolean', 'float', 'string', 'null', 'missing'])
def test_import_rejects_invalid_message_count(tmp_path, history_database, counter):
    archive = tmp_path/'history.zip'
    write_history_archive(archive, history_database, counter=counter)
    recipient = tmp_path/'recipient'
    with pytest.raises(delivery.HistoryImportError) as rejected:
        delivery.restore_history(archive, recipient, recipient/'temporary')
    assert rejected.value.code == 'archive_invalid'
    assert not (recipient/'current.json').exists()


def test_import_publishes_verified_message_count(tmp_path, history_database):
    archive = tmp_path/'history.zip'
    write_history_archive(archive, history_database, counter={'messages': 0})
    recipient = tmp_path/'recipient'
    result = delivery.restore_history(archive, recipient, recipient/'temporary')
    published = json.loads((recipient/'current.json').read_bytes())
    database = Path(published['workspace'])/'messages.sqlite3'
    assert result == published
    assert published['messages'] == delivery.fingerprints(database)['messages']['count'] == 0
    assert type(published['messages']) is int


def test_legacy_import_without_title_keeps_registration_unpublished(tmp_path, history_database):
    archive = tmp_path/'legacy.zip'
    write_history_archive(archive, history_database, counter={'messages': 0}, with_chat_title=False)
    recipient = tmp_path/'recipient'
    with pytest.raises(delivery.HistoryImportError) as rejected:
        delivery.restore_history(archive, recipient, recipient/'temporary')
    assert rejected.value.code == 'archive_invalid'
    assert not (recipient/'current.json').exists()
