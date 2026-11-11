"""Conservative classification of observed control HTML; no message identities."""
from dataclasses import dataclass, field
from hashlib import sha256
from html.parser import HTMLParser
import re


@dataclass
class _Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def has(self, value):
        return value in self.attrs.get('class', '').split()


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node('root'); self.stack = [self.root]; self.invalid = False

    def handle_starttag(self, tag, attrs):
        n = _Node(tag, dict(attrs)); self.stack[-1].children.append(n)
        if tag not in ('br', 'img', 'input', 'hr', 'meta', 'link', 'source', 'wbr'):
            self.stack.append(n)

    def handle_endtag(self, tag):
        if len(self.stack) == 1 or self.stack[-1].tag != tag:
            self.invalid = True
        else:
            self.stack.pop()

    def handle_data(self, data):
        if data.strip(): self.stack[-1].children.append(data)


def _nodes(node):
    return [c for c in node.children if isinstance(c, _Node)]


def _text(node):
    return ''.join(_text(c) if isinstance(c, _Node) else c for c in node.children)


def classify_control(markup):
    """Recognize real-shape AND action text. Names are display values, never IDs.

    The digest identifies evidence bytes only. Repeated observations of an event
    are not deduplicated into invented stable event/message identities.
    """
    result = {'kind': 'unknown', 'reason': 'unrecognized_control_structure',
              'evidence_sha256': sha256(markup.encode('utf-8')).hexdigest()}
    tree = _Tree()
    try: tree.feed(markup); tree.close()
    except Exception: return result | {'reason': 'invalid_html'}
    if tree.invalid or len(tree.stack) != 1:
        return result | {'reason': 'truncated_or_unbalanced_html'}
    roots = _nodes(tree.root)
    if len(roots) != 1: return result
    root = roots[0]
    if not root.has('messageWrapper--control') or root.attrs.get('role') != 'presentation':
        return result | {'reason': 'not_observed_control_root'}
    if any(isinstance(c,str) and c.strip() for c in root.children):return result
    containers = _nodes(root)
    if len(containers) != 1 or not containers[0].has('container'): return result
    if any(isinstance(c,str) and c.strip() for c in containers[0].children):return result
    children = _nodes(containers[0]); messages = [n for n in children if n.has('message')]
    if len(messages) != 1: return result
    extra = [n for n in children if n is not messages[0]]
    participants = []; parts = []
    for child in messages[0].children:
        if isinstance(child, str): parts.append(child)
        elif child.tag == 'button' and child.has('contact') and not _nodes(child) and _text(child).strip():
            participants.append(_text(child).strip()); parts.append(' <person> ')
        else: return result | {'reason': 'unexpected_action_markup'}
    action = re.sub(r'\s+', ' ', ''.join(parts)).strip()
    simple = {
        '<person> покинул(-а) чат': 'member_left',
        '<person> присоединился(-ась) к чату': 'member_joined',
        '<person> создал(-а) новый чат': 'chat_created',
        '<person> изменил(-а) фото чата': 'chat_photo_changed',
    }
    event = simple.get(action)
    if event is None and re.fullmatch(r'<person> добавил\(-а\) <person>(?: , <person>)*(?: и <person>)?', action):
        event = 'members_added'
    if action == '<person> удалил(-а) <person>': event = 'member_removed'
    if not participants and action == 'Звонок в чате завершён': event = 'call_finished'
    if not participants and re.fullmatch(r'.+ начал\(-а\) звонок в чате', action): event = 'call_started'
    if event is None: return result | {'reason': 'unrecognized_action_text'}
    if extra and (event != 'chat_photo_changed' or len(extra) != 1 or not extra[0].has('image')):
        return result | {'reason': 'unexpected_control_content'}
    return result | {'kind': 'service_event', 'reason': None, 'event_type': event,
                     'participant_displays': participants, 'action_template': action if participants else event,
                     'identity': 'unconfirmed_event_observation'}
