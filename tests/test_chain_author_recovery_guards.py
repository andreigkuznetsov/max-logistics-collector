"""Main's final author association must also hold in64 recovery mode."""
from dataclasses import asdict
import pytest
from tests.test_author_association import local_page,KEY


@pytest.mark.parametrize('recovery',[False,True])
@pytest.mark.parametrize('header,change_after_copy',[(True,1),(False,2)])
def test_recovery_never_accepts_connected_rebound_author(local_page,recovery,header,change_after_copy):
    page,adapter,resolver,records=local_page(header=header,change_after_copy=change_after_copy)
    adapter.recovery_enabled=recovery
    author=None;error=None
    try:author=resolver.resolve(KEY,'SAME BODY').author
    except Exception as caught:error=caught
    assert page.evaluate('window.rebound===true && originalCard.isConnected && originalCard.dataset.key==="B"')
    assert author is None, {'foreign_author':asdict(author),'error':str(error)}
    assert 'author-association.json' not in records


@pytest.mark.parametrize('header',[False,True])
def test_recovery_normal_author_has_final_full_key_and_same_physical_card(local_page,header):
    page,adapter,resolver,records=local_page(header=header)
    adapter.recovery_enabled=True
    result=resolver.resolve(KEY,'SAME BODY')
    assert result.author.name=='Alice'
    assert records['author-association.json']['key']==asdict(KEY)
    assert records['author-association.json']['same_physical_card'] is True
