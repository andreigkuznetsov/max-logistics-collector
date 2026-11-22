"""Generate offline Qt HTML, contents and the standalone guide from one source."""
from pathlib import Path
import argparse
import html
import json

ROOT = Path(__file__).resolve().parents[1]
HELP = ROOT / 'src/max_logistics_collector/data/help'


def render(data):
    manifest = json.loads((HELP/'screenshots.json').read_text(encoding='utf8'))
    annotations = {item['file']: item['annotations'] for item in manifest['screens']}
    if data['format'] != 1 or not data['sections']:
        raise ValueError('Expected a non-empty guide')
    escape = html.escape
    body = ['<html lang="ru"><head><meta charset="utf-8"><style>',
            'body{font-family:Segoe UI,sans-serif;font-size:11pt;color:#202124;}'
            'h1{font-size:19pt;color:#164c73;margin-top:30px;}h2{font-size:14pt;color:#164c73;}'
            'p,li{margin-bottom:9px;} .caption{color:#34495e;font-size:10pt;}'
            'a{color:#075ca8;}</style></head><body>',
            '<h1>Помощь — MAX Logistics Collector</h1>',
            '<p>Локальные материалы. Нажмите иллюстрацию, чтобы открыть её крупнее внутри приложения.</p>']
    text = ['РАБОТА С ПРИЛОЖЕНИЕМ — MAX Logistics Collector',
            'Локальное руководство. Первичная установка: отдельный FIRST-RUN-RU.txt.', '']
    toc = {'format': 1, 'sections': []}
    seen = set()
    def anchor(item):
        key = item['id']
        if key in seen or not key or not key.isascii() or not all(c.isalnum() or c == '-' for c in key):
            raise ValueError('Invalid or duplicate anchor')
        seen.add(key)
        return key
    def paragraph(value):
        body.append('<p>'+escape(value)+'</p>')
        text.extend([value, ''])
    for section in data['sections']:
        key = anchor(section)
        body.append(f'<h1 id="{key}"><a name="{key}">'+escape(section['title'])+'</a></h1>')
        text.extend([section['title'], ''])
        for intro in section['intro'].split('\n\n'):
            paragraph(intro)
        entry = dict(id=key, title=section['title'], children=[])
        toc['sections'].append(entry)
        for case in section['scenarios']:
            key = anchor(case)
            entry['children'].append(dict(id=key, title=case['title']))
            body.append(f'<h2 id="{key}"><a name="{key}">'+escape(case['title'])+'</a></h2>')
            text.extend([case['title'], ''])
            if case.get('intro'):
                paragraph(case['intro'])
            if case.get('start'):
                paragraph('Где начать: '+case['start'])
            if case.get('steps'):
                body.append('<ol>')
                for number, step in enumerate(case['steps'], 1):
                    body.append('<li>'+escape(step)+'</li>')
                    text.append(str(number)+') '+step)
                body.append('</ol>')
                text.append('')
            for value in case.get('paragraphs', []):
                paragraph(value)
            if case.get('result'):
                paragraph('Ожидаемый результат: '+case['result'])
            if case.get('cancel'):
                paragraph('Как отменить: '+case['cancel'])
            if case.get('trouble'):
                paragraph('Если возникла проблема. '+case['trouble'])
            images = ([(case['image'], case.get('caption', case['title']))] if case.get('image') else []) + case.get('extra_images', [])
            for filename, caption in images:
                if '/' in filename or not filename.endswith('.png'):
                    raise ValueError('Invalid screenshot name')
                location = 'images/'+filename
                body.append(f'<p><a href="{location}"><img src="{location}" width="300" alt="'+escape(caption,quote=True)+'"></a></p>')
                paragraph(caption.rstrip('.')+'.')
                marks = annotations[filename]
                if marks:
                    paragraph('На изображении — ' + ' '.join(
                        f"{mark['number']}. {mark['text'].rstrip('.')}." for mark in marks))
    body.append('</body></html>')
    return '\n'.join(body)+'\n', json.dumps(toc,ensure_ascii=False,indent=2)+'\n', '\n'.join(text).rstrip()+'\n'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    data = json.loads((HELP/'content.json').read_text(encoding='utf8'))
    outputs = zip((HELP/'guide.html', HELP/'toc.json', ROOT/'docs/customer/USER-GUIDE-RU.txt'), render(data))
    for path, content in outputs:
        if args.check:
            if path.read_text(encoding='utf8') != content:
                raise SystemExit('Out of date: '+str(path))
        else:
            path.write_text(content,encoding='utf8')
    print(f"Help content is consistent: {len(data['sections'])} chapters")


if __name__ == '__main__':
    main()
