"""Inert bounded HTML article extraction; never executes or fetches resources."""
from html.parser import HTMLParser
from pathlib import Path
import re
import hashlib
from .contracts import DocumentError
VERSION = 'rra-html-2'
VOID = {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
SKIP = {'script','style','nav','noscript','template','iframe','form','button'}
BLOCK = {'h1','h2','h3','h4','h5','h6','p','li','table','figure','math','img','pre','blockquote','dl'}
class ArticleParser(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source=source
        self.lines=[0]+[m.end() for m in re.finditer('\n',source)]
        self.root={'tag':'root','children':[],'parts':[],'path':'','start':0}
        self.stack=[self.root]
        self.count=0
        self.nodes={}
    def source_offset(self):
        line,col=self.getpos()
        return self.lines[line-1]+col
    def handle_starttag(self,tag,attrs):
        self.count+=1
        if self.count>150000 or len(self.stack)>200:
            raise DocumentError('HTML_COMPLEXITY_LIMIT','HTML node/depth budget exceeded.')
        parent=self.stack[-1]
        counts=parent.setdefault('child_counts',{})
        counts[tag]=counts.get(tag,0)+1
        node={'tag':tag,'attrs':dict(attrs),'children':[],'parts':[],'start':self.source_offset(),
            'end':self.source_offset()+len(self.get_starttag_text()),
            'path':parent['path']+'/'+tag+'['+str(counts[tag])+']'}
        self.nodes[node['path']]=node
        parent['children'].append(node)
        parent['parts'].append(node)
        if tag not in VOID: self.stack.append(node)
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID: self.handle_endtag(tag)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,0,-1):
            if self.stack[i]['tag']==tag:
                for node in self.stack[i:]: node['end']=self.source.find('>',self.source_offset())+1
                del self.stack[i:]
                return
    def handle_data(self,data):
        node=self.stack[-1]
        node['parts'].append(data)
        start=self.source_offset()
        end=self.source.find('<',start)
        node.setdefault('text_runs',[]).append({'text':data,'start':start,'end':len(self.source) if end<0 else end})
def text(node):
    if node['tag'] in SKIP or node.get('attrs',{}).get('aria-hidden')=='true' or 'hidden' in node.get('attrs',{}): return ''
    return ''.join(p if isinstance(p,str) else (' '+text(p)+' ') for p in node['parts'])
def process(path:Path):
    raw=path.read_bytes()
    if len(raw)>25*1024*1024: raise DocumentError('FILE_TOO_LARGE','HTML exceeds source size budget.')
    try: source=raw.decode('utf-8-sig',errors='strict')
    except UnicodeDecodeError: raise DocumentError('HTML_ENCODING_UNSUPPORTED','Only lossless UTF-8 HTML is supported.') from None
    parser=ArticleParser(source);parser.feed(source)
    if len(parser.stack)!=1: raise DocumentError('HTML_INCOMPLETE','Unclosed HTML elements; inspect source manually.')
    articles=[]
    def find(node):
        if node['tag']=='article': articles.append(node);return
        for c in node['children']: find(c)
    find(parser.root)
    if len(articles)!=1: raise DocumentError('HTML_ARTICLE_REQUIRED','Exactly one explicit article element required; landing/abstract/challenge pages are not full text.')
    blocks=[]; section=None
    def collect(node):
        nonlocal section
        if node['tag'] in SKIP or node.get('attrs',{}).get('aria-hidden')=='true' or 'hidden' in node.get('attrs',{}): return
        if node['tag'] in BLOCK:
            value=re.sub(r'\s+',' ',text(node)).strip()
            if node['tag']=='img': value=node['attrs'].get('alt','')
            if node['tag'].startswith('h'): section=value
            if value or node['tag'] in {'img','figure','math','table'}:
                bid='html-block-'+str(len(blocks)+1)
                blocks.append({'block_id':bid,'pdf_page':None,'section':section,'text':value,'element_path':node['path'],
                    'element_id':node['attrs'].get('id'),'source_char_span':{'start':node['start'],'end':node['end'],'encoding':'utf-8-sig decoded code points'},
                    'kind':node['tag'],'visual_review_required':node['tag'] in {'table','figure','img','math'},'embedded_resources_fetched':False})
            return
        for child in node['children']: collect(child)
    collect(articles[0])
    def representations(node):
        result=[]
        if node['tag'] in {'img','figure','table','math'}:
            result.append({'kind':node['tag'],'element_path':node['path'],'src':node.get('attrs',{}).get('src'),'alt':node.get('attrs',{}).get('alt')})
        for child in node['children']: result.extend(representations(child))
        return result
    for block in blocks:
        block['representations']=representations(parser.nodes[block['element_path']])
        block['visual_review_required']=bool(block['representations'])
    headings=[b for b in blocks if b['kind'] in {'h1','h2','h3','h4','h5','h6'}]
    body_sections=0
    for i,b in enumerate(blocks):
        if b['kind']=='h2' and re.search(r'(?i)\b(introduction|methods|materials|results|discussion)\b',b['text']):
            following=[]
            for c in blocks[i+1:]:
                if c['kind']=='h2': break
                following.append(c['text'])
            if sum(map(len,following))>=250: body_sections+=1
    if body_sections<2:
        raise DocumentError('HTML_FULLTEXT_INSUFFICIENT','Supported HTML requires at least two substantive body sections outside the abstract. Paywalls and abstract shells remain manual.')
    if len(blocks)<5 or sum(len(b['text']) for b in blocks)<1000 or len(headings)<2:
        raise DocumentError('HTML_FULLTEXT_INSUFFICIENT','Article body is absent or too limited; manual assessment required.')
    blocks.extend(header_blocks(parser,articles[0],blocks))
    return {'page_count':0,'pages':[],'blocks':blocks,'block_count':len(blocks),'status':'parsed',
        'sections':[{'block_id':b['block_id'],'text':b['text']} for b in headings],
        'figure_table_indicators':[{'block_id':b['block_id'],'kind':b['kind'],'text':b['text'][:200]} for b in blocks if b['visual_review_required']],
        'processing_limitations':['HTML structure does not prove completeness. Check identity/version and supplements.',
            'Scripts/styles/resources are not executed or downloaded. Inspect tables/figures/equations in a trusted browser; missing images cannot support claims.',
            'Whitespace normalized; locators bind derived text, element path and raw decoded character span to source hash.']}


# Metadata is appended, never inserted into the legacy body sequence. IDs depend
# on structural paths rather than quoted wording, and remain source-hash bound.
META_NAMES={'citation_title','citation_journal_title','citation_doi','citation_publisher',
            'citation_publication_date','dc.rights','dc.type','prism.publicationname'}

def header_blocks(parser,article,body):
    cutoff=min((b['source_char_span']['start'] for b in body if b['kind']=='h2'),default=article['end'])
    result=[]
    def add(node,value,span,identity,region,**extra):
        value=re.sub(r'\s+',' ',value).strip()
        if not value:return
        result.append({'block_id':identity,'pdf_page':None,'section':'Article header metadata',
            'text':value,'element_path':node['path'],'element_id':node['attrs'].get('id'),
            'source_char_span':{'start':span[0],'end':span[1],'encoding':'utf-8-sig decoded code points'},
            'kind':node['tag'],'source_region':region,'visual_review_required':False,
            'embedded_resources_fetched':False,'representations':[],**extra})
    def walk(node,inside_body=False):
        if node['start']>=cutoff or node['tag'] in SKIP or node.get('attrs',{}).get('role') in {'menu','navigation'} or node.get('attrs',{}).get('aria-hidden')=='true' or 'hidden' in node.get('attrs',{}):return
        nested=inside_body or node['tag'] in BLOCK
        if not nested:
            for i,run in enumerate(node.get('text_runs',[]),1):
                if run['start']>=cutoff:continue
                path=node['path']+'/text()['+str(i)+']'
                identity='html-header-'+hashlib.sha256(path.encode()).hexdigest()[:16]
                add(node,run['text'],(run['start'],run['end']),identity,'article_header',source_text_path=path)
        for child in node['children']:walk(child,nested)
    walk(article)
    def metadata_text(node):
        attrs=node.get('attrs',{})
        if node['tag'] in SKIP-{'button'} or attrs.get('role') in {'menu','navigation'} or attrs.get('aria-hidden')=='true' or 'hidden' in attrs:return ''
        if node['tag']=='button' and attrs.get('aria-controls')!='journal_context_menu':return ''
        return ''.join(p if isinstance(p,str) else ' '+metadata_text(p)+' ' for p in node['parts'])
    def citation_sections(node):
        if node['start']>=cutoff or node['tag'] in SKIP or node.get('attrs',{}).get('role') in {'menu','navigation'} or node.get('attrs',{}).get('aria-hidden')=='true' or 'hidden' in node.get('attrs',{}):return
        label=node.get('attrs',{}).get('aria-label','').lower()
        if label=='article citation and metadata':
            def journal_labels(n):
                if n['tag'] in SKIP-{'button'} or n.get('attrs',{}).get('role') in {'menu','navigation'} or n.get('attrs',{}).get('aria-hidden')=='true' or 'hidden' in n.get('attrs',{}):return []
                if n['tag']=='button' and n.get('attrs',{}).get('aria-controls')=='journal_context_menu':return [re.sub(r'\s+',' ',metadata_text(n)).strip()]
                return [value for c in n['children'] for value in journal_labels(c)]
            labels=[value for value in journal_labels(node) if value]
            if labels:
                add(node,metadata_text(node),(node['start'],node['end']),
                    'html-header-'+hashlib.sha256((node['path']+'/citation-metadata').encode()).hexdigest()[:16],
                    'article_header',metadata_roles=['journal_citation'],journal_labels=labels)
            return
        for child in node['children']:citation_sections(child)
    citation_sections(article)
    # Only recognized scholarly meta fields inside head, never site navigation,
    # scripts, arbitrary hidden text or challenge-page markup.
    def meta(node,in_head=False,blocked=False):
        blocked=blocked or node['tag'] in SKIP or node.get('attrs',{}).get('aria-hidden')=='true' or 'hidden' in node.get('attrs',{})
        if blocked:return
        in_head=in_head or node['tag']=='head'
        name=(node.get('attrs',{}).get('name') or node.get('attrs',{}).get('property') or '').lower()
        if in_head and node['tag']=='meta' and name in META_NAMES:
            add(node,node['attrs'].get('content',''),(node['start'],node['end']),
                'html-meta-'+hashlib.sha256(node['path'].encode()).hexdigest()[:16],
                'scholarly_meta',metadata_name=name)
        for child in node['children']:meta(child,in_head,blocked)
    meta(parser.root)
    return result
