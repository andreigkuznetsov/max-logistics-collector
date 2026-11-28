"""Previously observed calendar heading layouts for supervised refresh."""
from dataclasses import replace


LEGACY_DAY = '.capsuleSeparator .capsule'
LEAF_DAY = (
    '.scrollListContent > div.item > div.capsuleSeparator'
    ':is(:first-child, div.loader:first-child + div.capsuleSeparator)'
    ':nth-last-child(2)'
    ':has(+ div.block[role="listitem"] > .messageWrapper:only-child)'
    ' > span:only-child:not(.capsule):not(:has(*))'
)
OBSERVED_DAY = LEGACY_DAY + ', ' + LEAF_DAY


def observed_day_contract(contract):
    if contract.day == LEGACY_DAY:
        return replace(contract, day=OBSERVED_DAY)
    return contract


def leaf_day_selector(contract):
    return LEAF_DAY if contract.day == OBSERVED_DAY else None


VALID_LEAF_DAY_JS = """(n,message)=>{
    const divider=n.parentElement,item=divider.parentElement,loader=item.firstElementChild;
    const hasDirectText=e=>[...e.childNodes].some(x=>x.nodeType===3&&x.textContent.trim());
    const bounds=n.getBoundingClientRect(),block=divider.nextElementSibling;
    return bounds.width>0&&bounds.height>0&&
      n.checkVisibility({opacityProperty:true,visibilityProperty:true})&&
      block.querySelectorAll('.messageWrapper').length===1&&block.querySelectorAll(message).length===1&&
      !!n.textContent.trim()&&!hasDirectText(divider)&&!hasDirectText(item)&&
      !hasDirectText(block)&&
      (loader===divider||(!loader.textContent.trim()&&
        !loader.querySelector('.messageWrapper,.capsuleSeparator,.bubbleContent,img,video,audio')));
}"""
