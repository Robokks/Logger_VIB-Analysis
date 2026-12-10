"""Native Word XY scatter charts with an embedded editable XLSX workbook."""
import io
import numpy as np
from lxml import etree as E
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from docx.opc.part import Part
from docx.opc.packuri import PackURI
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import parse_xml
C="http://schemas.openxmlformats.org/drawingml/2006/chart"
A="http://schemas.openxmlformats.org/drawingml/2006/main"
R="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAX_SERIES_POINTS=20000
MAX_CHART_POINTS=200000
COLORS=("1769D2","00897B","8E44AD","D97706","334155","0E7490","BE185D","4D7C0F")
def node(parent,tag,ns=C,**attrs):
    return E.SubElement(parent,"{"+ns+"}"+tag,{k:str(v) for k,v in attrs.items()})
def val(parent,tag,value):return node(parent,tag,val=value)
def text(parent,tag,value):
    e=node(parent,tag);e.text=str(value);return e
def chart_title(parent,label):
    t=node(parent,"title");tx=node(t,"tx");rich=node(tx,"rich");node(rich,"bodyPr",A);node(rich,"lstStyle",A)
    para=node(rich,"p",A);run=node(para,"r",A);node(run,"rPr",A,lang="en-US");node(run,"t",A).text=str(label)
    node(t,"layout");val(t,"overlay",0)
def envelope(x,y,limit):
    x=np.asarray(x,dtype=float);y=np.asarray(y,dtype=float)
    if x.ndim!=1 or y.shape!=x.shape or not len(x):raise ValueError("Invalid Word chart series")
    if len(x)<=limit:return x,y
    edges=np.linspace(1,len(x)-1,(limit-2)//2+1,dtype=np.int64);idx=[0]
    for l,h in zip(edges[:-1],edges[1:]):
        if h<=l:continue
        z=y[l:h];good=np.flatnonzero(np.isfinite(z))
        if len(good):idx.extend(sorted(set((l+int(good[np.argmin(z[good])]),l+int(good[np.argmax(z[good])])))))
        else:idx.append(int(l))
    idx.append(len(x)-1);return x[idx],y[idx]
def cache(parent,tag,values,col):
    xy=node(parent,tag);ref=node(xy,"numRef");text(ref,"f",f"Data!${col}$2:${col}${len(values)+1}");ca=node(ref,"numCache")
    text(ca,"formatCode","General");val(ca,"ptCount",len(values))
    for i,v in enumerate(values):
        if np.isfinite(v):text(node(ca,"pt",idx=i),"v",repr(float(v)))
def series_title(parent,name,col):
    tx=node(parent,"tx");ref=node(tx,"strRef");text(ref,"f",f"Data!${col}$1");ca=node(ref,"strCache");val(ca,"ptCount",1);text(node(ca,"pt",idx=0),"v",name)
def add_axis(area,ident,cross,pos,label):
    ax=node(area,"valAx");val(ax,"axId",ident);scale=node(ax,"scaling");val(scale,"orientation","minMax");val(ax,"delete",0);val(ax,"axPos",pos)
    if pos=="l":node(ax,"majorGridlines")
    if label:chart_title(ax,label)
    node(ax,"numFmt",formatCode="General",sourceLinked=0);val(ax,"majorTickMark","out");val(ax,"minorTickMark","none");val(ax,"tickLblPos","nextTo");val(ax,"crossAx",cross);val(ax,"crosses","autoZero");val(ax,"crossBetween","midCat")
def add_chart(doc,title,rows,points,xlabel="X",ylabel="Y"):
    if not rows:raise ValueError("No numerical series for native Word chart")
    if len(rows)>160:raise ValueError("Word chart supports at most 160 exported traces")
    if len(points)>MAX_CHART_POINTS//2:raise ValueError("Too many cursor points for one Word chart; clear some points")
    if any(not np.isfinite(x) or not np.isfinite(y) for _,x,y in points):raise ValueError("Nonfinite cursor coordinates")
    limit=min(MAX_SERIES_POINTS,max(4,(MAX_CHART_POINTS-len(points))//len(rows)))
    prepared=[];reduced=[]
    for name,x,y in rows:
        xx,yy=envelope(x,y,limit);prepared.append((str(name),xx,yy,False))
        if len(xx)<len(x):reduced.append((name,len(x),len(xx)))
    if points:prepared.append(("Cursor / picked points",np.array([p[1] for p in points]),np.array([p[2] for p in points]),True))
    wb=Workbook(write_only=True);ws=wb.create_sheet("Data");ws.append([v for name,_,_,_ in prepared for v in (name,"Y")])
    for i in range(max(len(x) for _,x,_,_ in prepared)):
        ws.append([v for _,x,y,_ in prepared for v in (float(x[i]) if i<len(x) and np.isfinite(x[i]) else None,float(y[i]) if i<len(y) and np.isfinite(y[i]) else None)])
    pts=wb.create_sheet("Cursor points");pts.append(["Series / cursor","X","Y"])
    for name,x,y in points:pts.append([str(name),float(x),float(y)])
    bio=io.BytesIO();wb.save(bio);pkg=doc.part.package
    book=Part(pkg.next_partname("/word/embeddings/plotData%d.xlsx"),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",bio.getvalue(),pkg)
    root=E.Element("{"+C+"}chartSpace",nsmap={"c":C,"a":A,"r":R});val(root,"date1904",0);val(root,"lang","en-US")
    ch=node(root,"chart");chart_title(ch,title);val(ch,"autoTitleDeleted",0);area=node(ch,"plotArea");node(area,"layout");scatter=node(area,"scatterChart");val(scatter,"scatterStyle","lineMarker");val(scatter,"varyColors",0)
    for i,(name,x,y,marker) in enumerate(prepared):
        s=node(scatter,"ser");val(s,"idx",i);val(s,"order",i);col=get_column_letter(2*i+1);series_title(s,name,col)
        sp=node(s,"spPr");ln=node(sp,"ln",A,w=19050)
        if marker:node(ln,"noFill",A)
        else:node(node(ln,"solidFill",A),"srgbClr",A,val=COLORS[i%len(COLORS)])
        mark=node(s,"marker");val(mark,"symbol","circle" if marker else "none")
        if marker:
            val(mark,"size",7);sp=node(mark,"spPr");node(node(sp,"solidFill",A),"srgbClr",A,val="E76F51");node(node(node(sp,"ln",A),"solidFill",A),"srgbClr",A,val="A63D20")
        cache(s,"xVal",x,col);cache(s,"yVal",y,get_column_letter(2*i+2));val(s,"smooth",0)
    val(scatter,"axId",100);val(scatter,"axId",200);add_axis(area,100,200,"b",xlabel);add_axis(area,200,100,"l",ylabel)
    legend=node(ch,"legend");val(legend,"legendPos","b");node(legend,"layout");val(legend,"overlay",0);val(ch,"plotVisOnly",1);val(ch,"dispBlanksAs","gap");val(ch,"showDLblsOverMax",0)
    part=Part(pkg.next_partname("/word/charts/chart%d.xml"),"application/vnd.openxmlformats-officedocument.drawingml.chart+xml",b"",pkg)
    rid=part.relate_to(book,RT.PACKAGE);external=node(root,"externalData",**{"{"+R+"}id":rid});val(external,"autoUpdate",0)
    part._blob=E.tostring(root,xml_declaration=True,encoding="UTF-8",standalone=True)
    rel=doc.part.relate_to(part,RT.CHART);para=doc.add_paragraph();run=para.add_run();ident=doc.part.next_id
    run._r.append(parse_xml(f'<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0"><wp:extent cx="5760720" cy="3200400"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:docPr id="{ident}" name="Vibration chart {ident}"/><wp:cNvGraphicFramePr/><a:graphic xmlns:a="{A}"><a:graphicData uri="{C}"><c:chart xmlns:c="{C}" xmlns:r="{R}" r:id="{rel}"/></a:graphicData></a:graphic></wp:inline></w:drawing>'))
    return reduced,[(name,x,y) for name,x,y,marker in prepared if not marker]
