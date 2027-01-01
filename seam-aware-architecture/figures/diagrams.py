"""The series' diagrams, as small multiples drawn by one canvas engine.

Each diagram is a few panels of the same kind of picture: components as boxes, media as capsules, and the edges
between them, typed by what they carry. Positions are fractions of a panel's drawing area, so a node keeps its
place across panels and across screen widths; panels sit side by side on a wide screen and stack on a narrow one.
The engine comes in two builds from one template: the plain one, and one that can cross out a node or an edge, for
the diagrams in CROSSING, which show what a change removes.

- Part 1: record, triangle (Proposition 1), bucket (from T1), masking, wired, copies, grain, medium, order, bulkhead.
- Part 2: genesis, migrations (Proposition 3), lookback_places (T11), decouple (T12), fixes2.
- Part 3: servicegraph, latent, loops, fixes3, gauge.
- Part 4: controlparty, fixes4, overflow, ledger, arbiter, assertion, weakpoint.

  DIAGRAMS: name -> spec;  block(name) -> the post's HTML for one diagram (canvas, script, caption)
"""
from __future__ import annotations

import json

_TEMPLATE = r"""var dark=function(){return window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches;};
function pal(){return dark()?{bg:'#1e1e1e',ink:'#e6e6e6',sub:'#a9b1b6',comp:'#d4d1cc',compFill:'#262626',med:'#c4b5fd',medFill:'#2e2650',edge:'#b0bec5',rule:'#33383a'}:{bg:'#ffffff',ink:'#1f2937',sub:'#5f6b73',comp:'#1f2937',compFill:'#ffffff',med:'#7c3aed',medFill:'#f3f0ff',edge:'#6b7280',rule:'#e8e5e1'};}
function F(size,bold){return (bold?'bold ':'')+size+'px sans-serif';}
function fit(s,maxW,size,bold){var f=size;while(f>8){ctx.font=F(f,bold);if(ctx.measureText(s).width<=maxW)break;f--;}return F(f,bold);}
function T(s,x,y,al,col,font){ctx.font=font;ctx.fillStyle=col;ctx.textAlign=al;ctx.textBaseline='middle';ctx.fillText(s,Math.round(x),Math.round(y));}
function rr(x,y,w,h,r){r=Math.min(r,h/2,w/2);ctx.beginPath();ctx.moveTo(x+r,y);ctx.lineTo(x+w-r,y);ctx.arc(x+w-r,y+r,r,-Math.PI/2,0);ctx.lineTo(x+w,y+h-r);ctx.arc(x+w-r,y+h-r,r,0,Math.PI/2);ctx.lineTo(x+r,y+h);ctx.arc(x+r,y+h-r,r,Math.PI/2,Math.PI);ctx.lineTo(x,y+r);ctx.arc(x+r,y+r,r,Math.PI,1.5*Math.PI);ctx.closePath();}
function head(x,y,a,col){var s=8;ctx.fillStyle=col;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x-s*Math.cos(a-0.42),y-s*Math.sin(a-0.42));ctx.lineTo(x-s*Math.cos(a+0.42),y-s*Math.sin(a+0.42));ctx.closePath();ctx.fill();}
function exit(b,dx,dy){var m=3,t;if(b.n.k==='med'){var r=b.h/2,a=Math.max(0,b.w/2-r),ty=dy?r/Math.abs(dy):1e9;if(Math.abs(dx*ty)<=a){t=ty;}else{var cx=dx>0?a:-a,dc=dx*cx;t=dc+Math.sqrt(Math.max(0,dc*dc-cx*cx+r*r));}t+=m;}else{var tx=dx?(b.w/2+m)/Math.abs(dx):1e9,tz=dy?(b.h/2+m)/Math.abs(dy):1e9;t=Math.min(tx,tz);}return [b.cx+dx*t,b.cy+dy*t];}
function boxes(p,px,py,pw,ph,P){var top=50,bot=30,inset=21,dh=ph-top-bot-2*inset,B={};p.nodes.forEach(function(n){var maxW=(n.w||G.nw)*pw,f1=fit(n.label,maxW-14,12,true);ctx.font=f1;var w=ctx.measureText(n.label).width;var f2=null;if(n.l2){f2=fit(n.l2,maxW-14,11,false);ctx.font=f2;w=Math.max(w,ctx.measureText(n.l2).width);}w=Math.min(maxW,w+18);var h=n.l2?38:26;B[n.id]={cx:Math.max(px+w/2+1,Math.min(px+pw-w/2-1,px+n.x*pw)),cy:py+top+inset+n.y*dh,w:w,h:h,n:n,f1:f1,f2:f2};});return B;}
function panel(i,px,py,pw,ph,P){var p=G.panels[i],B=boxes(p,px,py,pw,ph,P);
T(p.title,px+pw/2,py+12,'center',P.ink,fit(p.title,pw-8,13,true));T(p.sub,px+pw/2,py+30,'center',P.sub,fit(p.sub,pw-8,11,false));
var labels=[];p.edges.forEach(function(e){var a=B[e.a],b=B[e.b],dx=b.cx-a.cx,dy=b.cy-a.cy,d=Math.sqrt(dx*dx+dy*dy);dx/=d;dy/=d;var s=exit(a,dx,dy),t=exit(b,-dx,-dy);
ctx.strokeStyle=P.edge;ctx.lineWidth=1.6;ctx.setLineDash(e.k==='dash'?[5,4]:[]);ctx.beginPath();ctx.moveTo(s[0],s[1]);ctx.lineTo(t[0],t[1]);ctx.stroke();ctx.setLineDash([]);
var ang=Math.atan2(t[1]-s[1],t[0]-s[0]);if(e.k==='arrow'||e.k==='both'){head(t[0],t[1],ang,P.edge);}if(e.k==='both'){head(s[0],s[1],ang+Math.PI,P.edge);}
if(e.label){var f=e.t===undefined?0.5:e.t;labels.push([e.label,s[0]+(t[0]-s[0])*f,s[1]+(t[1]-s[1])*f]);}});
p.nodes.forEach(function(n){var b=B[n.id],med=n.k==='med';rr(b.cx-b.w/2,b.cy-b.h/2,b.w,b.h,med?b.h/2:6);ctx.fillStyle=med?P.medFill:P.compFill;ctx.fill();@@node_stroke@@
if(n.l2){T(n.label,b.cx,b.cy-8,'center',P.ink,b.f1);T(n.l2,b.cx,b.cy+9,'center',P.sub,b.f2);}else{T(n.label,b.cx,b.cy,'center',P.ink,b.f1);}@@node_cross@@});
labels.forEach(function(l){var lines=l[0].split('|'),f=F(11,false);ctx.font=f;var w=0;lines.forEach(function(s){w=Math.max(w,ctx.measureText(s).width);});var h=14*lines.length;ctx.fillStyle=P.bg;ctx.fillRect(l[1]-w/2-3,l[2]-h/2-1,w+6,h+2);lines.forEach(function(s,k){T(s,l[1],l[2]-h/2+7+14*k,'center',P.sub,f);});});
T(p.result,px+pw/2,py+ph-10,'center',P.ink,fit(p.result,pw-8,12,true));}
function legend(y,W,pad,P,dry){var x=pad,rows=1;G.legend.forEach(function(it){var f=F(11,false);ctx.font=f;var tw=ctx.measureText(it[1]).width;if(x>pad&&x+28+tw>W-pad){x=pad;y+=20;rows++;}if(!dry){var ek={line:1,dash:1,arrow:1,both:1}[it[0]]?it[0]:null;if(ek){ctx.strokeStyle=P.edge;ctx.lineWidth=1.6;ctx.setLineDash(ek==='dash'?[5,4]:[]);ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+22,y);ctx.stroke();ctx.setLineDash([]);if(ek==='arrow'||ek==='both'){head(x+22,y,0,P.edge);}if(ek==='both'){head(x,y,Math.PI,P.edge);}}else{var med=it[0]==='med'@@legend_off@@;rr(x,y-7,22,14,med?7:3);ctx.fillStyle=med?P.medFill:P.compFill;ctx.fill();@@legend_stroke@@}T(it[1],x+28,y,'left',P.sub,f);}x+=28+tw+18;});return rows;}
function draw(){var W=cv.clientWidth;if(W<10)return;var P=pal(),pad=8,gap=18,n=G.panels.length,cols=W>=G.bp?Math.min(n,G.cols):1,rows=Math.ceil(n/cols);
var pw=cols>1?(W-2*pad-(cols-1)*gap)/cols:Math.min(W-2*pad,G.nmax),ph=G.ph;
var lh=20*legend(0,W,pad,P,true);var H=rows*ph+(rows-1)*gap+lh+14;cv.style.height=H+'px';if(cv.clientHeight&&cv.clientHeight!==H){cv.style.height=(2*H-cv.clientHeight)+'px';}
var dpr=window.devicePixelRatio||1;cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr);ctx.setTransform(cv.width/W,0,0,cv.height/H,0,0);ctx.fillStyle=P.bg;ctx.fillRect(0,0,W,H);
for(var i=0;i<n;i++){var c=i%cols,r=Math.floor(i/cols),px=cols>1?pad+c*(pw+gap):(W-pw)/2,py=r*(ph+gap);
if(i>0){ctx.fillStyle=P.rule;if(c>0)ctx.fillRect(Math.round(px-gap/2),py+8,1,ph-8);else ctx.fillRect(pad,Math.round(py-gap/2),W-2*pad,1);}panel(i,px,py,pw,ph,P);}
legend(rows*ph+(rows-1)*gap+12,W,pad,P,false);}
if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',draw);}else{draw();}
window.addEventListener('load',draw);window.addEventListener('resize',draw);
var mq=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)');if(mq&&mq.addEventListener){mq.addEventListener('change',draw);}"""

# The engine's variation points, each slot (Part 1's code, Part 2's): Part 2 crosses a node out in place, a
# configuration that breaks the medium's condition, in the drawing and in its legend. Part 1's blocks keep their
# engine byte for byte, so the crossing is filled in for Part 2's diagrams alone.
SLOTS = {
    'node_stroke': ("ctx.lineWidth=med?2.2:1.6;ctx.strokeStyle=med?P.med:P.comp;ctx.stroke();",
                    "ctx.lineWidth=med?2.2:1.6;ctx.strokeStyle=med?P.med:(n.off?P.sub:P.comp);ctx.setLineDash(n.off?[4,3]:[]);"
                    "ctx.stroke();ctx.setLineDash([]);"),
    'node_cross': ("",
                   "if(n.off){ctx.strokeStyle=P.sub;ctx.lineWidth=1.4;ctx.beginPath();ctx.moveTo(b.cx-b.w/2+5,b.cy+b.h/2-5);"
                   "ctx.lineTo(b.cx+b.w/2-5,b.cy-b.h/2+5);ctx.stroke();}"),
    'legend_off': ("", ",off=it[0]==='off'"),
    'legend_stroke': ("ctx.lineWidth=med?2:1.4;ctx.strokeStyle=med?P.med:P.comp;ctx.stroke();",
                      "ctx.lineWidth=med?2:1.4;ctx.strokeStyle=med?P.med:(off?P.sub:P.comp);ctx.setLineDash(off?[4,3]:[]);"
                      "ctx.stroke();ctx.setLineDash([]);if(off){ctx.beginPath();ctx.moveTo(x+4,y+5);ctx.lineTo(x+18,y-5);"
                      "ctx.stroke();}"),
}


def engine(crossing: bool) -> str:
    """The diagrams' canvas script: the template with each slot filled with Part 1's code, or with `crossing` Part 2's."""
    out = _TEMPLATE
    for name, (plain, crossed) in SLOTS.items():
        assert out.count('@@%s@@' % name) == 1, name
        out = out.replace('@@%s@@' % name, crossed if crossing else plain)
    return out



def _node(i, k, label, x, y, **kw):
    return {'id': i, 'k': k, 'label': label, 'x': x, 'y': y, **kw}


def _edge(a, b, k='line', label='', **kw):
    return {'a': a, 'b': b, 'k': k, 'label': label, **kw}


# Services A, B and C keep one place in every panel; only the media change.
_A, _B, _C = (0.15, 0.34), (0.85, 0.34), (0.5, 1.0)


def _services():
    return [_node('a', 'comp', 'Service A', *_A), _node('b', 'comp', 'Service B', *_B),
            _node('c', 'comp', 'Service C', *_C)]


TRIANGLE = {
    'nw': 0.36, 'bp': 600, 'cols': 3, 'nmax': 380, 'ph': 290,
    'legend': [['comp', 'a service'], ['med', 'a queue, drawn as a node']],
    'panels': [
        {'title': 'Three queues, one per pair', 'sub': 'a burst fills only its two queues',
         'nodes': _services() + [_node('ab', 'med', 'Queue AB', 0.5, 0.0), _node('bc', 'med', 'Queue BC', 0.72, 0.67),
                                 _node('ac', 'med', 'Queue AC', 0.28, 0.67)],
         'edges': [_edge('a', 'ab'), _edge('ab', 'b'), _edge('b', 'bc'), _edge('bc', 'c'), _edge('a', 'ac'),
                   _edge('ac', 'c')],
         'result': '3 media, each shared by 2'},
        {'title': 'One queue shared by all three', 'sub': 'a burst fills the one shared queue',
         'nodes': _services() + [_node('abc', 'med', 'Queue ABC', 0.5, 0.6)],
         'edges': [_edge('a', 'abc'), _edge('b', 'abc'), _edge('c', 'abc')],
         'result': '1 medium, shared by 3'},
        {'title': 'The drawing of arrows for both', 'sub': 'a line per pair sharing a queue',
         'nodes': _services(),
         'edges': [_edge('a', 'b'), _edge('b', 'c'), _edge('a', 'c')],
         'result': 'the same 3 lines either way'},
    ],
    'aria': ('Three panels with services A, B and C in the same places. First panel: three queues, AB, BC and AC, '
             'each drawn as a node joined to the two services that share it. Second panel: one queue, ABC, joined '
             'to all three services. Third panel: the drawing of arrows for either system, a line between every two '
             'services, the same three lines for both.'),
    'caption': ('Two systems, one drawing. Three services that each share a separate queue with each other service, '
                'and three services that share one queue, differ in where a burst goes: into one pair\'s queue, or '
                'into the queue all three depend on. Joining every two services that share a queue gives the same '
                'three lines for both, so a drawing of arrows cannot say which system it shows. Only the drawing '
                'with the queues as nodes tells them apart.'),
}

RECORD = {
    'nw': 0.3, 'bp': 600, 'cols': 2, 'nmax': 380, 'ph': 420,
    'legend': [['comp', 'a component, or one copy of it'], ['med', 'a shared record, drawn as a node']],
    'panels': [
        {'title': 'As architecture is usually drawn', 'sub': 'three boxes and two calls, each one true',
         'nodes': [_node('p', 'comp', 'DNS Planner', 0.5, 0.0), _node('e', 'comp', 'DNS Enactor', 0.5, 0.5),
                   _node('r', 'comp', 'Route53', 0.5, 1.0)],
         'edges': [_edge('p', 'e', 'arrow'), _edge('e', 'r', 'arrow')],
         'result': 'the record is one arrow: no copies, no order'},
        {'title': 'With the record drawn as a node', 'sub': 'the Enactor runs in three Availability Zones',
         'nodes': [_node('p', 'comp', 'DNS Planner', 0.5, 0.0),
                   _node('z1', 'comp', 'Enactor', 0.17, 0.3, l2='zone 1'),
                   _node('z2', 'comp', 'Enactor', 0.5, 0.3, l2='zone 2'),
                   _node('z3', 'comp', 'Enactor', 0.83, 0.3, l2='zone 3'),
                   _node('rec', 'med', "DynamoDB's DNS record", 0.5, 0.76, l2='inside: plan generations in order',
                         w=0.72),
                   _node('r', 'comp', 'Route53', 0.5, 1.0)],
         'edges': [_edge('p', 'z1', 'arrow'), _edge('p', 'z2', 'arrow'), _edge('p', 'z3', 'arrow'),
                   _edge('z1', 'rec', 'arrow', 'check, then write', t=0.3),
                   _edge('z2', 'rec', 'arrow', 'check, then write', t=0.64),
                   _edge('z3', 'rec', 'arrow', 'check, then write', t=0.3),
                   _edge('rec', 'r', 'arrow', 'serve')],
         'result': 'two components, three writers, an order inside'},
    ],
    'aria': ('Two panels. As architecture is usually drawn: DNS Planner above DNS Enactor above Route53, with an '
             'arrow from each to the next. With the record drawn as a node: the DNS Planner with an arrow to each of '
             'three copies of the Enactor, in zones 1, 2 and 3. Each copy checks, then writes, one node, the DNS '
             "record of DynamoDB's regional endpoint, whose inside is the plan generations in order. Route53 serves the record."),
    'caption': ('The arrow into Route53 is all the usual drawing shows of the DNS record for DynamoDB\'s regional endpoint, '
                'and it is true. The figure shows '
                'the same system twice, once as boxes and calls and once with the endpoint\'s record drawn as a node. '
                'The record has two components, the Enactor that writes it and Route53 that serves it, so a drawing '
                'of arrows keeps its ends. It drops the rest: three copies of the Enactor, one per Availability Zone, '
                'each checking the record and then writing it, and an inside, the order of plan generations every '
                'write is meant to respect. Drawn from AWS\'s public summary. Reading the applied plan and the plans '
                'the clean-up deletes as one record is this post\'s.'),
}

BUCKET = {
    'nw': 0.33, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 420,
    'legend': [['comp', 'a component, with its copies'], ['med', 'a medium'], ['both', 'reads it, writes it and deletes from it']],
    'panels': [
        {'title': 'As drawn for request flow', 'sub': 'the parties official drawings join to the bucket',
         'nodes': [_node('i', 'comp', 'Ingesters', 0.22, 0.0, party='ingester'),
                   _node('k', 'comp', 'Compactor', 0.78, 0.0, party='compactor'),
                   _node('o', 'med', 'Blocks bucket', 0.5, 0.5, w=0.5),
                   _node('s', 'comp', 'Store-gateways', 0.22, 1.0, w=0.36, party='store-gateway')],
         'edges': [_edge('i', 'o'), _edge('k', 'o'), _edge('o', 's')],
         'result': '3 parties, joined without roles or copies'},
        {'title': 'The register entry', 'sub': 'Mimir 3.2.7, from its source and deployment',
         'nodes': [_node('i', 'comp', 'Ingester', 0.16, 0.0, l2='3 copies', party='ingester'),
                   _node('k', 'comp', 'Compactor', 0.84, 0.0, l2='1 copy', party='compactor'),
                   _node('o', 'med', 'Blocks bucket', 0.5, 0.42, l2='5 components, 19 processes', w=0.58),
                   _node('s', 'comp', 'Store-gateway', 0.16, 1.0, l2='3 copies', party='store-gateway'),
                   _node('q', 'comp', 'Querier', 0.5, 1.0, l2='6 copies', party='querier'),
                   _node('rq', 'comp', "Ruler's querier", 0.84, 1.0, l2='6 copies', w=0.37, party='ruler-querier')],
         'edges': [_edge('i', 'o', 'arrow', 'append|blocks', roles=['write'], t=0.5),
                   _edge('k', 'o', 'both', 'compact, rewrite|index, delete', roles=['read', 'write', 'control'], t=0.5),
                   _edge('o', 's', 'arrow', 'read|blocks', roles=['read'], t=0.62),
                   _edge('o', 'q', 'arrow', 'read|the index', roles=['read'], t=0.36),
                   _edge('o', 'rq', 'arrow', 'read|the index', roles=['read'], t=0.62)],
         'result': '5 parties, 3 roles, 19 processes'},
    ],
    'aria': ('Two panels. As drawn for request flow: the blocks bucket joined to the ingesters, the compactor and the '
             'store-gateways, the three parties the official drawings join to it. The register entry, Mimir 3.2.7: '
             'the blocks bucket, 5 components and 19 processes. The ingester, 3 copies, appends blocks. The '
             'compactor, 1 copy, compacts, rewrites the index, marks, deletes and applies retention. The '
             "store-gateway, 3 copies, reads blocks. The querier, 6 copies, and the ruler's querier, 6 copies, read "
             'the index.'),
    'caption': ('One bucket, two views: three parties joined for request flow, and five parties with their roles in '
                'the register. The first panel shows the blocks bucket with the three parties the official drawings '
                'join to it. The second shows the same bucket\'s register entry, read from Mimir 3.2.7\'s source and '
                'rendered deployment: five components, 19 processes, and the role each one plays. The queriers and '
                'the ruler\'s queriers read the bucket index the compactor writes. Every party also reads and writes '
                'the small seed file for usage statistics, left off for space.'),
}

# Four of Mimir 3.2.7's components and two of their media (T1): the overrides join all four, so the bucket draws no
# arrow of its own (Proposition 1, third item; T3 counts it masked).
_D, _I, _Q, _S = (0.87, 0.0), (0.13, 0.67), (0.5, 0.5), (0.87, 0.67)  # the querier inside the others' triangle, so six lines never cross


def _four():
    return [_node('d', 'comp', 'Distributor', *_D, party='distributor'),
            _node('i', 'comp', 'Ingester', *_I, party='ingester'),
            _node('q', 'comp', 'Querier', *_Q, party='querier'),
            _node('s', 'comp', 'Store-gateway', *_S, party='store-gateway')]


_OV = _node('ov', 'med', 'Runtime overrides', 0.3, 0.0, w=0.42, medium='overrides:/etc/mimir/overrides.yaml')
MASKING = {
    'nw': 0.34, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 340,
    'legend': [['comp', 'a component'], ['med', 'a shared medium, drawn as a node']],
    'panels': [
        {'title': 'Two media, one inside the other', 'sub': 'the bucket\'s parties all touch the overrides',
         'nodes': _four() + [_OV, _node('bk', 'med', 'Blocks bucket', 0.5, 1.0, w=0.52, l2='masked by the overrides',
                                       medium='bucket:blocks-bucket')],
         'edges': [_edge(c, 'ov') for c in 'diqs'] + [_edge(c, 'bk') for c in 'iqs'],
         'result': 'two media, six pairs joined'},
        {'title': 'The drawing of arrows', 'sub': 'a line per pair sharing a medium',
         'nodes': _four(),
         'edges': [_edge(a, b) for a, b in ('di', 'dq', 'ds', 'iq', 'is', 'qs')],
         'result': 'the same six lines with or without the bucket'},
    ],
    'aria': ('Two panels with the distributor, the ingester, the querier and the store-gateway in the same places. '
             'First: the runtime overrides joined to all four, and the blocks bucket, masked by the overrides, joined to '
             'the ingester, the querier and the store-gateway. Second: the drawing of arrows, a line between every two '
             'of the four, the same six lines with the bucket or without it.'),
    'caption': ('A medium can vanish and leave the drawing as it was. The figure takes four of Mimir 3.2.7\'s '
                'components and two of the media they share, as measured. Every party of the bucket is also a party of '
                'the overrides, so every pair the bucket joins is already joined, and the drawing of arrows is the same '
                'six lines with the bucket or without it. In the whole deployment eight of the eleven media of two or '
                'more components are masked this way, the blocks bucket and the Kafka topic among them.'),
}

# One more querier (Mimir 3.2.7, T1): every medium the querier touches gains one process.
# Where each medium sits, in _QMEDIA's order: the longest name alone on top, the two next longest on the outer
# rows where they can be wider, and the rest on the inner rows, so no ray from the querier passes behind a medium.
_RING = [(0.5, 0.0, 0.5), (0.15, 0.5, 0.34), (0.85, 0.5, 0.34), (0.15, 0.75, 0.34), (0.15, 1.0, 0.4),
         (0.85, 0.75, 0.34), (0.15, 0.25, 0.42), (0.85, 0.25, 0.4), (0.85, 1.0, 0.4)]
_QMEDIA = [('overrides:/etc/mimir/overrides.yaml', 'Runtime overrides', 31),
           ('gossip:gossip-ring', 'Gossip cluster', 27),
           ('ring:ingester-partitions', 'Partition ring', 20),
           ('ring:partition-ingesters/ring', 'Ingester ring', 20),
           ('bucket:blocks-bucket', 'Blocks bucket', 19),
           ('cache:memcached-metadata', 'Metadata cache', 17),
           ('ring:multi-zone/store-gateway', 'Store-gateway ring', 15),
           ('queue:query-scheduler', "Scheduler's queue", 10),
           ('ring:collectors/querier', "Querier's ring", 6)]
COPIES = {
    'nw': 0.34, 'bp': 10000, 'cols': 1, 'nmax': 640, 'ph': 540,
    'legend': [['comp', 'the querier'], ['med', 'a medium it touches']],
    'panels': [
        {'title': 'One more querier', 'sub': 'processes on each medium, before and after',
         'nodes': [_node('q', 'comp', 'Querier', 0.5, 0.625, l2='6 to 7 copies', w=0.31, party='querier')] +
                  [_node('m%d' % k, 'med', label, x, y, l2='%d to %d' % (n, n + 1), medium=m, w=w)
                   for k, ((m, label, n), (x, y, w)) in enumerate(zip(_QMEDIA, _RING))],
         'edges': [_edge('q', 'm%d' % k) for k in range(len(_QMEDIA))],
         'result': 'nine media gain a process, no line is added'},
    ],
    'aria': ('One panel. The querier, 6 copies becoming 7, at the center, joined to the nine media it touches, each '
             'labeled with its processes before and after: runtime overrides 31 to 32, gossip cluster 27 to 28, '
             'partition ring 20 to 21, ingester ring 20 to 21, blocks bucket 19 to 20, metadata cache 17 to 18, '
             "store-gateway ring 15 to 16, the scheduler's queue 10 to 11, the querier's ring 6 to 7."),
    'caption': ('Replication moves every medium a component touches, at once. One more querier in Mimir 3.2.7\'s '
                'deployment adds a process to each of the nine media the querier touches, from the runtime overrides '
                'to its own ring. Each new process sees each medium through a separate view after a separate '
                'delay. The logical arity of every medium stays put, so on the arity plane all nine points move '
                'straight up, and no diagram of components changes.'),
}

# Mimir 3.2.7 at the read-write grain (T3): the four media at two boxes all join read and backend.
_GMEDIA = [('cache:memcached-metadata', 'Metadata cache', 17), ('ring:multi-zone/store-gateway', 'Store-gateway ring', 15),
           ('queue:query-scheduler', "Scheduler's queue", 10), ('queue:ruler-query-scheduler', "Rule path's queue", 10)]
GRAIN = {
    'nw': 0.34, 'bp': 700, 'cols': 2, 'nmax': 380, 'ph': 540,
    'legend': [['comp', 'a group of the read-write mode'], ['med', 'a medium the groups share']],
    'panels': [
        {'title': 'Read, write, backend', 'sub': 'the media that now sit at two boxes',
         'nodes': [_node('r', 'comp', 'Read', 0.1, 0.5, l2='group'), _node('b', 'comp', 'Backend', 0.9, 0.5, l2='group')] +
                  [_node('g%d' % k, 'med', label, 0.5, y, l2='%d processes' % n, medium=m, w=0.42)
                   for k, ((m, label, n), y) in enumerate(zip(_GMEDIA, (0.0, 0.33, 0.67, 1.0)))],
         'edges': [_edge(x, 'g%d' % k) for k in range(4) for x in 'rb'],
         'result': 'four media, each between the same two boxes'},
        {'title': 'As the middle drawing can show them', 'sub': 'one arrow between the two boxes',
         'nodes': [_node('r', 'comp', 'Read', 0.1, 0.5, l2='group'), _node('b', 'comp', 'Backend', 0.9, 0.5, l2='group')],
         'edges': [_edge('r', 'b', 'line', '10 media,|35 processes')],
         'result': 'one line for these four and six more'},
    ],
    'aria': ('Two panels. First: the read box and the backend box of Mimir\'s read-write grouping, with four media '
             'between them, each joined to both: the metadata cache with 17 processes, the store-gateway ring with 15, the '
             "scheduler's queue with 10 and the rule path's queue with 10. Second: the same two boxes joined by one line labeled "
             '10 media, 35 processes: the four, and the six media that join all three boxes.'),
    'caption': ('A coarser drawing turns lost ends into lost copies, and then stacks the media. At the grain of '
                'Mimir\'s read-write mode, the four seams that lost their ends at the grain of components sit at two '
                'boxes, and all four join the same pair, read and backend. The most the middle drawing can give them is '
                'one line between read and backend, and that line also carries the six media that join all three '
                'boxes, the runtime overrides among them: ten media, touched by all 35 of the deployment\'s '
                'processes.'),
}

# Cairn v4's ruler (T2): the media it touched in 28 simulated hours, and the bucket it is wired to and never read.
WIRED = {
    'nw': 0.37, 'bp': 10000, 'cols': 1, 'nmax': 640, 'ph': 420,
    'legend': [['comp', 'the ruler'], ['med', 'a medium'], ['line', 'touched in the run'], ['dash', 'wired and never touched']],
    'panels': [
        {'title': "Cairn v4's ruler", 'sub': 'its media over 28 simulated hours',
         'nodes': [_node('r', 'comp', 'Ruler', 0.5, 0.5, l2='2 copies'),
                   _node('ir', 'med', 'Ingester ring', 0.15, 0.25, l2='read', medium='kv:collectors/ring'),
                   _node('mc', 'med', 'Metadata cache', 0.85, 0.25, l2='read, write', medium='cache:metadata-cache'),
                   _node('sg', 'med', 'Store-gateway ring', 0.5, 0.0, l2='read', medium='kv:store-gateway', w=0.5),
                   _node('rr', 'med', "Ruler's ring", 0.15, 0.75, l2='read, write', medium='kv:ruler'),
                   _node('rb', 'med', 'Rules bucket', 0.85, 0.75, l2='read', medium='bucket:s3-rules'),
                   _node('bb', 'med', 'Blocks bucket', 0.5, 1.0, l2='wired, unread', medium='bucket:s3')],
         'edges': [_edge('r', m) for m in ('ir', 'mc', 'sg', 'rr', 'rb')] + [_edge('r', 'bb', 'dash')],
         'result': 'five media touched, the bucket wired and idle'},
    ],
    'aria': ("One panel. Cairn v4's ruler, 2 copies, at the center. Solid lines to the media it touched over 28 "
             "simulated hours: the ingester ring (read), the metadata cache (read and write), the store-gateway ring "
             "(read), the ruler's ring (read and write) and the rules bucket (read). A dashed line to the blocks bucket, "
             'labeled wired: the ruler is wired to it and never touched it.'),
    'caption': ('Configuration and a run disagree about who shares the bucket. Over 28 simulated hours Cairn\'s '
                'fourth-version ruler touched five media and never the blocks bucket it is wired to, because a rule '
                'looks back five minutes and that data lives in the ingesters. A register built from configuration '
                'would list the ruler as a party of the bucket, and one built from calls would miss it. The register keeps '
                'both, tagged.'),
}

# Definition 3: copies that see one stock after a delay and write it, a drain set by the stock, and an overflow.
MEDIUM = {
    'nw': 0.38, 'bp': 10000, 'cols': 1, 'nmax': 640, 'ph': 380,
    'legend': [['comp', 'a copy, the drain or the overflow'], ['med', 'the stock'],
               ['both', 'writes the stock, sees it after a delay']],
    'panels': [
        {'title': 'One medium, from inside', 'sub': 'each copy writes the stock and sees it late',
         'nodes': [_node('c1', 'comp', 'Copy 1', 0.21, 0.0, l2='view, delay, policy', w=0.42),
                   _node('c2', 'comp', 'Copy 2', 0.21, 0.5, l2='view, delay, policy', w=0.42),
                   _node('c3', 'comp', 'Copy n', 0.21, 1.0, l2='view, delay, policy', w=0.42),
                   _node('x', 'med', 'The stock', 0.75, 0.5, l2='up to its capacity', w=0.5),
                   _node('mu', 'comp', 'Drain', 0.75, 0.0, l2='a rate set by the stock', w=0.5),
                   _node('o', 'comp', 'Overflow', 0.75, 1.0, l2='dropped, retried or held', w=0.52)],
         'edges': [_edge('c1', 'x', 'both'),
                   _edge('c2', 'x', 'both'),
                   _edge('c3', 'x', 'both'),
                   _edge('x', 'mu', 'arrow'), _edge('x', 'o', 'arrow', 'at capacity')],
         'result': 'n views of one stock, late by different delays'},
    ],
    'aria': ('One panel. Three copies on the left, labeled copy 1, copy 2 and copy n, each with its own view, delay '
             'and policy, and each joined to the stock on the right by a two-headed line: it writes the stock and sees '
             'it late. Above the stock is the drain, at a rate the stock sets, and below it the overflow, which takes '
             'what arrives at capacity and is dropped, retried or held.'),
    'caption': ('Each copy sees the medium as it was at a different moment. Definition 3 drawn: each copy writes one stock, '
                'sees it through its own view after its own delay, and acts through its own policy. The '
                'stock drains at a rate it sets itself, and what arrives at capacity overflows. Each element is the home of one kind of seam, and the number of copies is the arity.'),
}

# Three designs that remove an order seam, beside the check-then-write they replace.
_C1, _C2 = (0.15, 0.05), (0.85, 0.05)


def _two():
    return [_node('c1', 'comp', 'Copy', *_C1, l2='one'), _node('c2', 'comp', 'Copy', *_C2, l2='two')]


ORDER = {
    'nw': 0.36, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 300,
    'legend': [['comp', 'a copy, its view or a sequencer'], ['med', 'the shared record'], ['dash', 'a delayed view of the record'],
               ['both', 'a write the record tests, and its outcome']],
    'panels': [
        {'title': 'Check, then write', 'sub': 'one checks a delayed view, one writes',
         'nodes': _two() + [_node('r', 'med', 'Record', 0.5, 0.95), _node('v', 'comp', 'View', 0.12, 0.6, l2='delayed')],
         'edges': [_edge('r', 'v', 'dash'), _edge('v', 'c1', 'arrow', 'check'),
                   _edge('c1', 'r', 'arrow', 'write,|later', t=0.55), _edge('c2', 'r', 'arrow', 'write', t=0.55)],
         'result': 'the order is whatever timing gives'},
        {'title': 'One sequencer', 'sub': 'a holder outside the record orders every write',
         'nodes': _two() + [_node('s', 'comp', 'Sequencer', 0.5, 0.5, l2='leader, lock, token', w=0.5),
                            _node('r', 'med', 'Record', 0.5, 0.95)],
         'edges': [_edge('c1', 's', 'arrow'), _edge('c2', 's', 'arrow'), _edge('s', 'r', 'arrow', 'in order')],
         'result': 'one order, at the cost of one holder'},
        {'title': 'The record decides', 'sub': 'a rule inside the record settles the order',
         'nodes': _two() + [_node('r', 'med', 'Record', 0.5, 0.95, l2='merge or compare-and-swap', w=0.8)],
         'edges': [_edge('c1', 'r', 'both', 'tested|write'), _edge('c2', 'r', 'both')],
         'result': 'no view between the check and the write'},
    ],
    'aria': ('Three panels, with two copies of one component in the same places above a shared record. First, check '
             'then write: one copy checks the record through a delayed view, drawn dashed, while the other writes it, '
             'and the first copy\'s write lands later, with nothing to order the two. Second, one sequencer: both copies send their writes to a sequencer outside the record, '
             'a leader, lock or token, which writes the record in order. Third, the record decides: each copy\'s write '
             'is tested by the record\'s rule, a merge or a compare-and-swap, which settles the order and returns the outcome.'),
    'caption': ('An order seam closes when nothing stands between the check and the write. The first panel is the '
                'check-then-write of the DynamoDB record: a decision taken on a delayed view and a write that lands '
                'later. The seam closes outside the record or inside it. A sequencer gives every write one order, as '
                'the single token of a single-track railway does. Inside the record, a merge that keeps the newer '
                'generation makes the order irrelevant, and a compare-and-swap tests the record itself, which is how '
                'Mimir\'s high-availability tracker changes its key.'),
}

# A shared stock against one share per tenant (Mimir's query-scheduler bounds each tenant's share).
BULKHEAD = {
    'nw': 0.26, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 320,
    'legend': [['comp', 'a tenant, or the queriers'], ['med', 'a stock in the queue']],
    'panels': [
        {'title': 'One shared stock', 'sub': 'every tenant waits in one queue',
         'nodes': [_node('a', 'comp', 'Tenant A', 0.12, 0.0, l2='bursting'), _node('b', 'comp', 'Tenant B', 0.5, 0.0),
                   _node('c', 'comp', 'Tenant C', 0.88, 0.0), _node('q', 'med', 'Queue', 0.5, 0.5, w=0.3),
                   _node('w', 'comp', 'Queriers', 0.5, 1.0)],
         'edges': [_edge('a', 'q', 'arrow', 'burst'), _edge('b', 'q', 'arrow'), _edge('c', 'q', 'arrow'),
                   _edge('q', 'w', 'arrow')],
         'result': "A's burst fills the stock B and C wait in"},
        {'title': 'A share per tenant', 'sub': "each tenant's share has its own bound",
         'nodes': [_node('a', 'comp', 'Tenant A', 0.12, 0.0, l2='bursting'), _node('b', 'comp', 'Tenant B', 0.5, 0.0),
                   _node('c', 'comp', 'Tenant C', 0.88, 0.0),
                   _node('sa', 'med', 'Share A', 0.12, 0.5, l2='full'), _node('sb', 'med', 'Share B', 0.5, 0.5),
                   _node('sc', 'med', 'Share C', 0.88, 0.5), _node('w', 'comp', 'Queriers', 0.5, 1.0)],
         'edges': [_edge('a', 'sa', 'arrow', 'burst'), _edge('b', 'sb', 'arrow'), _edge('c', 'sc', 'arrow'),
                   _edge('sa', 'w', 'arrow'), _edge('sb', 'w', 'arrow'), _edge('sc', 'w', 'arrow')],
         'result': "A's share fills, and the queriers stay shared"},
        {'title': 'Shuffle shards', 'sub': 'each tenant on two of four queriers, Q1 to Q4',
         'nodes': [_node('a', 'comp', 'Tenant A', 0.12, 0.0, l2='bursting'), _node('b', 'comp', 'Tenant B', 0.5, 0.0),
                   _node('c', 'comp', 'Tenant C', 0.88, 0.0)] +
                  [_node('q%d' % k, 'comp', 'Q%d' % k, x, 1.0, w=0.16) for k, x in ((1, 0.1), (2, 0.37), (3, 0.63), (4, 0.9))],
         'edges': [_edge('a', 'q1', 'arrow'), _edge('a', 'q2', 'arrow'), _edge('b', 'q2', 'arrow'),
                   _edge('b', 'q3', 'arrow'), _edge('c', 'q3', 'arrow'), _edge('c', 'q4', 'arrow')],
         'result': 'A reaches half the queriers, and B keeps one'},
    ],
    'aria': ('Three panels. First, one shared stock: tenants A, B and C send requests into one queue, served by the '
             'queriers. Tenant A is bursting and fills the queue all three wait in. Second, a share per tenant: each '
             "tenant has its own share of the queue, at most 100 outstanding requests in Mimir. A's share is full and "
             'refuses A, B and C are served, and the queriers behind the shares are still shared. Third, shuffle '
             'shards: four queriers, and each tenant sends to two of them: A to queriers 1 and 2, B to 2 and 3, C to 3 '
             'and 4, so any two tenants share at most one querier.'),
    'caption': ('A bulkhead turns one shared stock into shares. With one queue, a burst from one tenant fills the '
                'stock every tenant waits in, and a trap triggered there holds every tenant. With a share per tenant, '
                'as Mimir\'s query-scheduler bounds each tenant to 100 outstanding requests per scheduler, the burst '
                'fills its own share and is refused there. The queriers behind the shares are still one shared medium. '
                'Shuffle sharding, which Mimir also offers, splits them too: each tenant reaches a few queriers, chosen '
                'so that two tenants rarely share many, and a burst reaches only its own few.'),
}

ENGINE, ENGINE2 = engine(crossing=False), engine(crossing=True)
_CORNER = {'oo': (0.0, 0.0), 'no': (1.0, 0.0), 'on': (0.0, 1.0), 'nn': (1.0, 1.0)}


def _cfg(i, a, b, **kw):
    """A configuration: the first party's value over the second party's, at its corner of the square."""
    x, y = _CORNER[i]
    return _node(i, 'comp', a, x, y, l2=b, **kw)


MIGRATIONS = {
    'nw': 0.42, 'bp': 700, 'cols': 2, 'nmax': 400, 'ph': 340,
    'legend': [['comp', 'a configuration the condition holds on'], ['off', 'a mixed configuration that breaks it'],
               ['med', 'a third value, outside old and new']],
    'panels': [
        {'title': 'Both mixed configurations break', 'sub': 'rings to gossip, ingest storage in place',
         'nodes': [_cfg('oo', 'A: old', 'B: old'), _cfg('no', 'A: new', 'B: old', off=True),
                   _cfg('on', 'A: old', 'B: new', off=True), _cfg('nn', 'A: new', 'B: new'),
                   _node('m1', 'med', 'Third value', 0.5, 0.36, l2='the old value leads'),
                   _node('m2', 'med', 'Third value', 0.5, 0.68, l2='the new value leads')],
         'edges': [_edge('oo', 'm1', 'arrow', 'switch on'), _edge('m1', 'm2', 'arrow', 'switch the lead'),
                   _edge('m2', 'nn', 'arrow', 'switch off')],
         'result': 'a third value, outside old and new'},
        {'title': 'One mixed configuration holds', 'sub': 'shuffle sharding: writers, then readers',
         'nodes': [_cfg('oo', 'writers: old', 'readers: old'), _cfg('no', 'writers: new', 'readers: old'),
                   _cfg('on', 'writers: old', 'readers: new', off=True), _cfg('nn', 'writers: new', 'readers: new')],
         'edges': [_edge('oo', 'no', 'arrow', 'writers|first'),
                   _edge('no', 'nn', 'arrow', 'readers after|the data\'s|lifetime')],
         'result': 'an order, and a wait'},
    ],
    'aria': ('Two panels, each a square of four configurations of two parties, old values at the top left and new '
             'values at the bottom right, with the procedure drawn as arrows. First, both mixed configurations break, '
             'as when the rings move from Consul to gossip and when ingest storage is enabled in place: both mixed '
             'corners are crossed out, and the path runs through a third value outside old and new, first with the '
             'old value leading and then with the new, and ends with the third value switched off. Second, one mixed '
             'configuration holds, as when shuffle sharding is enabled: only new readers with old writers is crossed '
             'out, and the path switches the writers first and the readers after the lifetime of the data they read.'),
    'caption': ('Mimir\'s three documented migrations take one of two shapes. Each panel is a change of two parties, '
                'drawn as the four configurations of their old and new values, with a mixed configuration crossed out '
                'where it breaks the condition the medium needs. Where both mixed configurations break, the procedure '
                'passes through a third value outside old and new: the mirror of the ring stores when the rings move '
                'from Consul to gossip, and the dual write when ingest storage is enabled in place. Where one holds, as '
                'when shuffle sharding is enabled, the procedure is an order, writers first, and a wait as long as the '
                'data the readers need, 13 hours in the documentation. The in-place migration to ingest storage states '
                'its switches and leaves out the 12-hour wait its data needs.'),
}

# Parts 3 and 4: one diagram per pattern, and Proposition 5's graph, drawn by the derived engine.
_LOADS = {'lc': ('Load on c', 0.15, 0.0), 'le': ('Load on e', 0.85, 0.0), 'ld': ('Load on d', 0.12, 1.0)}
_ANOMALIES = {'ac': ('Anomaly of c', 0.15, 0.36), 'ae': ('Anomaly of e', 0.85, 0.36), 'ad': ('Anomaly of d', 0.5, 1.0)}


def _measured():
    return [_node(i, 'comp', label, x, y) for i, (label, x, y) in {**_LOADS, **_ANOMALIES}.items()]


def _load_edges():
    return [_edge('l' + a[1], a, 'arrow') for a in _ANOMALIES]


LATENT = {
    'nw': 0.3, 'bp': 700, 'cols': 2, 'nmax': 400, 'ph': 400,
    'legend': [['comp', 'a measured variable'], ['med', "the medium's state"], ['off', 'a variable the data lacks'], ['arrow', 'a cause'], ['both', "FCI's mark: a cause outside the data"]],
    'panels': [
        {'title': 'The system', 'sub': 'Definition 7: one state, three parties',
         'nodes': _measured() + [_node('x', 'med', 'Medium state', 0.5, 0.48, l2='unmeasured', w=0.4)],
         'edges': _load_edges() + [_edge('x', a, 'arrow') for a in _ANOMALIES],
         'result': 'no call joins two parties'},
        {'title': 'What FCI returns', 'sub': 'Proposition 5: both ends of every pair marked',
         'nodes': _measured() + [_node('x', 'comp', 'Medium state', 0.5, 0.48, l2='not in the data', w=0.4, off=True)],
         'edges': _load_edges() + [_edge('ac', 'ae', 'both'), _edge('ae', 'ad', 'both'), _edge('ad', 'ac', 'both')],
         'result': 'a group of parties, never a name'},
    ],
    'aria': ('Two panels with every variable in the same place. First, the system of Definition 7: a measured load on '
             'each of three components, c, d and e, points to that component\'s anomaly, and the medium state in the '
             'middle, which nobody measures, points to all three anomalies. No arrow joins two anomalies. Second, what '
             'FCI returns: the same loads point to the same anomalies, the medium state is crossed out as absent from '
             'the data, and every two anomalies are joined by one edge with an arrowhead at each end.'),
    'caption': ('A medium nobody measures is a latent common cause of its parties\' anomalies. In the first panel the '
                'medium\'s state acts on three parties that never call each other, and a measured load acts on each '
                'party alone. FCI sees the loads and the anomalies and never the state. By Proposition 5 it keeps every '
                'two anomalies adjacent and puts an arrowhead at each end, its mark for a cause outside the data, so '
                'the medium comes back as a group of components and never as a name.'),
}

LOOPS = {
    'nw': 0.38, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 340,
    'legend': [['comp', 'a converter, owned by one component'], ['med', 'the shared stock']],
    'panels': [
        {'title': 'Two loops through one stock', 'sub': 'each converter is correct where it sits',
         'nodes': [_node('t', 'comp', 'Timeout', 0.5, 0.0, l2='latency to error'),
                   _node('r', 'comp', 'Retry policy', 0.12, 0.5, l2='error to requests'),
                   _node('e', 'comp', 'Error reporting', 0.88, 0.5, l2='error to CPU work'),
                   _node('s', 'med', 'Shared stock', 0.5, 1.0, l2='load to latency')],
         'edges': [_edge('s', 't', 'arrow', 'latency'), _edge('t', 'r', 'arrow', 'error'),
                   _edge('r', 's', 'arrow', 'requests'), _edge('t', 'e', 'arrow', 'error'),
                   _edge('e', 's', 'arrow', 'CPU work')],
         'result': 'the gain around a loop multiplies its gains'},
    ],
    'aria': ('One panel, four converters in a diamond. A shared stock at the bottom turns load into latency, and a '
             'timeout at the top turns latency into error. On the left a retry policy turns error into requests, and '
             'on the right error reporting turns error into CPU work. Both feed the shared stock, which closes two '
             'loops through it.'),
    'caption': ('A loop that crosses domains belongs to no component. Each converter is correct where it sits, and each '
                'has an owner, while the gain around a loop is the product of gains no one of them sees. A retry storm '
                'closes the loop through the retry policy. Cloudflare\'s report records most of the other loop: the '
                'systems that enrich uncaught errors consumed large amounts of CPU, and the report traces the slower '
                'responses of the period to it. A response slow enough to cross a timeout closes it. The Converter '
                'Loop Audit follows each converter\'s '
                'output until it comes back as an input and records the loop in the register.'),
}

GAUGE = {
    'nw': 0.5, 'bp': 10000, 'cols': 1, 'nmax': 520, 'ph': 400,
    'legend': [['comp', 'a component, or the owner'], ['med', 'the feature file'], ['dash', 'reads the gauge']],
    'panels': [
        {'title': 'A gauge on the medium', 'sub': 'every component reports itself healthy',
         'nodes': [_node('ch', 'comp', 'ClickHouse cluster', 0.66, 0.0, l2='health check passes'),
                   _node('job', 'comp', 'Generation job', 0.66, 0.36, l2='healthy, five-minute cycle', w=0.6),
                   _node('f', 'med', 'Feature file', 0.66, 0.7, l2='about 60, then over 200 features', w=0.7),
                   _node('px', 'comp', 'Every proxy', 0.66, 1.0, l2='preallocates 200'),
                   _node('o', 'comp', 'Owner', 0.19, 1.0, l2='alerts before 200', w=0.38)],
         'edges': [_edge('ch', 'job', 'arrow'), _edge('job', 'f', 'arrow', 'writes'), _edge('f', 'px', 'arrow', 'loads'),
                   _edge('f', 'o', 'dash', 'gauge')],
         'result': 'one reading on the file covers every proxy'},
    ],
    'aria': ('One panel. A ClickHouse cluster feeds a generation job, the job writes the feature file, which went from '
             'about 60 to over 200 features, and every proxy loads the file into space preallocated for 200. The '
             'cluster and the job each report themselves healthy, and the job rewrites the file every five minutes. An owner reads '
             'the file\'s feature count '
             'through a dashed gauge line and alerts before the count reaches 200.'),
    'caption': ('Health checks see components, and the gauge sees the medium. Every component of Cloudflare\'s chain '
                'could report itself healthy while the feature file grew past what the proxies preallocate. A gauge '
                'on the file, its feature count against the 200 the proxies allow, reads the medium where it is '
                'written, before any proxy loads it, and one reading there covers the whole fleet.'),
}

OVERFLOW = {
    'nw': 0.42, 'bp': 10000, 'cols': 1, 'nmax': 520, 'ph': 300,
    'legend': [['comp', 'a party, or the action when full'], ['med', 'the stock'], ['dash', 'taken when the stock is full']],
    'panels': [
        {'title': 'A stock with a chosen bound', 'sub': 'the bound and the action at it are decisions',
         'nodes': [_node('in', 'comp', 'Senders', 0.27, 0.0),
                   _node('q', 'med', 'Stock', 0.26, 0.5, l2='a bound the owner picks', w=0.5),
                   _node('w', 'comp', 'Workers', 0.27, 1.0, l2='c of them'),
                   _node('a', 'comp', 'When full', 0.78, 0.5, l2='refuse, hold or shed', w=0.44)],
         'edges': [_edge('in', 'q', 'arrow', 'enqueue'), _edge('q', 'w', 'arrow', 'dequeue'), _edge('q', 'a', 'dash')],
         'result': 'the bound decides what overload looks like'},
    ],
    'aria': ('One panel. Senders enqueue into a stock whose bound the owner picks, and c workers dequeue from it. A '
             'dashed line from the stock leads to the action taken when it is full: refuse, hold or shed. On Cairn\'s '
             'query path the queue refused with status 429 at its bound. At Mimir\'s default of 100 per tenant the '
             'median delay was 1.418 seconds with 78.4 queries answered per second, and at the workers\' count of 16 '
             'it was 0.144 seconds with 72.2 answered per second.'),
    'caption': ('The bound decides what overload looks like. A stock\'s bound and its action when full are both '
                'decisions. On Cairn\'s query path the queue refuses a tenant\'s query with status 429 at its bound. '
                'At Mimir\'s default of 100 per tenant it held work the 16 workers could not start, and the median '
                'delay was 1.418 seconds, against 0.144 seconds with the bound at the workers\' count, which answered '
                'about six fewer queries per second. Means of five seeds.'),
}

LEDGER = {
    'nw': 0.34, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 330,
    'legend': [['comp', 'a copy, or the budget'], ['med', 'the shared medium'], ['arrow', 'sends retries'],
               ['line', 'draws on the budget']],
    'panels': [
        {'title': 'One budget for the medium', 'sub': 'every copy draws on one count',
         'nodes': [_node('c%d' % k, 'comp', 'Copy %d' % k, 0.5, y) for k, y in ((1, 0.0), (2, 0.5), (3, 1.0))]
                  + [_node('b', 'comp', 'Retry budget', 0.17, 0.5, l2='one pooled count', w=0.36),
                     _node('s', 'med', 'Shared backend', 0.82, 0.5, l2='takes the retries', w=0.38)],
         'edges': [_edge('c1', 'b', 'line', 'draws'), _edge('c2', 'b'), _edge('c3', 'b'),
                   _edge('c1', 's', 'arrow'), _edge('c2', 's', 'arrow'), _edge('c3', 's', 'arrow', 'retries')],
         'result': 'the owner sees the total and can change it'},
    ],
    'aria': ('One panel. Three copies of a client in a column, none with a budget of its own. Each sends its retries '
             'straight to the shared backend on the right, and each draws on one pooled retry budget on the left, a '
             'single count the owner sets, so the retries the backend takes stay within it.'),
    'caption': ('A retry budget per party bounds each party, and the medium receives their sum. gRPC keeps its token '
                'count per client channel, so a backend behind many copies of many clients takes as many budgets as '
                'there are channels, and no one adds them up. The Gain Ledger moves the budget to the medium: one '
                'count that every party draws on, recorded in the register with an owner who can see the total.'),
}

ARBITER = {
    'nw': 0.3, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 330,
    'legend': [['comp', 'a copy of one controller, or the cap'], ['med', 'the shared signal'],
               ['both', 'reads the signal and acts on it']],
    'panels': [
        {'title': 'One signal, one decider', 'sub': 'the register names who acts on the delay',
         'nodes': [_node('f%d' % k, 'comp', 'Copy %d' % k, x, 0.0) for k, x in ((1, 0.12), (2, 0.4), (3, 0.68))]
                  + [_node('q', 'med', 'Shared queue', 0.3, 0.6, l2='one signal: its delay', w=0.48),
                     _node('w', 'comp', 'Workers', 0.3, 1.0),
                     _node('o', 'comp', "Owner's cap", 0.8, 0.6, l2="at workers' count", w=0.4)],
         'edges': [_edge('f1', 'q', 'arrow'), _edge('f2', 'q', 'arrow', 'enqueue,|no local cap', t=0.35),
                   _edge('f3', 'q', 'arrow'), _edge('q', 'w', 'arrow'), _edge('o', 'q', 'both')],
         'result': 'the copies send, and one control reads and acts'},
    ],
    'aria': ('One panel. Three copies of one controller send into a shared queue whose one signal is its delay. They '
             'keep no local cap of their own and only enqueue. The queue owner\'s cap, joined to the queue both '
             'ways, is the one control that reads the delay and acts on it, at the workers\' count, and the queue '
             'feeds the workers. In Cairn\'s runs eight frontend copies, each with its own adaptive limit, gave a '
             'median delay of 0.682 seconds, and the owner\'s cap gave 0.144 seconds at every number of copies.'),
    'caption': ('Copies of one controller read one signal and act on it, so each reads what the others set. On the '
                'query queue each frontend copy\'s adaptive limit timed a delay the other copies kept up, and with '
                'eight copies the median delay was 0.682 seconds. Naming one control as the one that decides, here '
                'the queue owner\'s cap at the workers\' count, gave 0.144 seconds whatever the number of copies, and '
                'the Signal Arbiter records that choice in the register.'),
}

ASSERTION = {
    'nw': 0.3, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 320,
    'legend': [['comp', 'a copy and its view, or the condition'], ['med', 'the medium the views come from'], ['both', 'reads its view and admits by it'], ['dash', 'a view cut off from the medium']],
    'panels': [
        {'title': 'A declared condition on a view', 'sub': 'each copy divides a limit by the peers it sees',
         'nodes': [_node('d1', 'comp', 'Copy 1', 0.12, 0.0, l2='sees 2 of 3'),
                   _node('d2', 'comp', 'Copy 2', 0.46, 0.0, l2='sees 2 of 3'),
                   _node('d3', 'comp', 'Copy 3', 0.86, 0.0, l2='sees only itself', w=0.37),
                   _node('g', 'med', 'Membership', 0.28, 1.0, l2='split: copy 3 cut off', w=0.47),
                   _node('c', 'comp', 'Declared condition', 0.88, 1.0, l2='counts at least half', w=0.44)],
         'edges': [_edge('d1', 'g', 'both'), _edge('d2', 'g', 'both'), _edge('d3', 'g', 'dash', 'cut off', t=0.7),
                   _edge('c', 'd3', 'arrow', 'counts 2, not 1')],
         'result': 'the assumption becomes a checked condition'},
    ],
    'aria': ('One panel. Three copies of one component divide a shared limit by the peers each sees through a '
             'membership medium. Copies 1 and 2 each see 2 of 3. Copy 3 is cut off, drawn as a dashed line, and sees '
             'only itself. A declared condition makes each copy count at least half the configured copies, so copy 3 counts 2, not 1. '
             'In the runs the three admitted 1.52 times the rate before the cut without the condition and 1.34 times '
             'with it, under its bound of 1.5.'),
    'caption': ('A view that lives in code cannot be questioned, and a declared one can. Each distributor divides the '
                'tenant\'s limit by the peers it sees, and the one cut off from gossip sees only itself and admits the '
                'whole limit. Declaring that a count below half the configured replicas is wrong, the bounded count of '
                'Proposition 8, turns that assumption into a checked condition. Without it the three distributors '
                'admitted 1.52 times the rate before the cut, and with it 1.34, under its bound of 1.5. Means of five '
                'seeds.'),
}

WEAKPOINT = {
    'nw': 0.24, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 360,
    'legend': [['comp', 'a party writing, or the throttle'], ['med', 'the shared limit']],
    'panels': [
        {'title': 'Where it gives way, chosen', 'sub': 'a throttle in front of one party',
         'nodes': [_node('a', 'comp', 'Party A', 0.1, 0.0), _node('b', 'comp', 'Party B', 0.37, 0.0),
                   _node('c', 'comp', 'Party C', 0.63, 0.0),
                   _node('d', 'comp', 'Party D', 0.9, 0.0, l2='waits'),
                   _node('t', 'comp', 'Throttle', 0.82, 0.42, l2='the chosen place', w=0.38),
                   _node('p', 'med', 'Shared limit', 0.42, 0.62, l2='at its maximum, refuses all', w=0.6),
                   _node('s', 'comp', 'Database', 0.42, 1.0)],
         'edges': [_edge(i, 'p', 'arrow') for i in 'abc'] + [_edge('d', 't', 'arrow'), _edge('t', 'p', 'arrow'),
                                                               _edge('p', 's', 'arrow')],
         'result': 'one party waits, the others keep writing'},
    ],
    'aria': ('One panel. Four parties write through a shared limit to a database. A throttle at peak stands in front '
             'of party D, which waits, and parties A, B and C keep writing through the limit. Without the throttle '
             'the limit, at its maximum, refuses every party.'),
    'caption': ('A seam gives way where it is weakest unless someone chooses the place. At its maximum a shared limit '
                'refuses every party behind it, as GitHub\'s database proxy refused writes for every product when it '
                'reached its maximum number of connections. A throttle in front of one party chooses the place: on '
                'March 23, 2022 the team throttled webhooks at peak, a weak point chosen during the incident, and one '
                'product\'s deliveries waited while the others kept writing.'),
}


# Part 2: the eight genesis moves, each drawn as the incidence after the move, what it replaced crossed out.
def _move(title, sub, nodes, edges, result):
    return {'title': title, 'sub': sub, 'nodes': nodes, 'edges': edges, 'result': result}


GENESIS = {
    'nw': 0.4, 'bp': 600, 'cols': 2, 'nmax': 380, 'ph': 210,
    'legend': [['comp', 'a component, or a copy'], ['med', 'a medium'], ['off', 'what the move replaced'], ['dash', 'a value read or set, with no request']],
    'panels': [
        _move('Pooling', 'two stores become one', [
            _node('a', 'comp', 'Service A', 0.25, 0.0), _node('b', 'comp', 'Service B', 0.75, 0.0),
            _node('sa', 'med', 'Store of A', 0.08, 0.52, off=True), _node('sb', 'med', 'Store of B', 0.92, 0.52, off=True),
            _node('db', 'med', 'Shared database', 0.5, 1.0, w=0.5)],
            [_edge('a', 'db'), _edge('b', 'db')], 'more ends'),
        _move('Accretion', 'a party joins, one change at a time', [
            _node('p', 'comp', 'Producer', 0.12, 0.0), _node('c1', 'comp', 'Consumer', 0.5, 0.0),
            _node('c2', 'comp', 'New consumer', 0.88, 0.0), _node('t', 'med', 'Topic', 0.5, 1.0)],
            [_edge('p', 't', 'arrow'), _edge('t', 'c1', 'arrow'), _edge('t', 'c2', 'arrow')],
            'more ends, gradually'),
        _move('Indirection', 'a log replaces the push', [
            _node('d', 'comp', 'Writer', 0.12, 0.0), _node('i', 'comp', 'Reader', 0.88, 0.0),
            _node('push', 'comp', 'Push', 0.5, 0.0, off=True), _node('l', 'med', 'Log', 0.5, 1.0)],
            [_edge('d', 'l', 'arrow', 'writes'), _edge('l', 'i', 'arrow', 'consumes')],
            'an inside, and later more ends'),
        _move('Control', 'a loop reads a shared signal and acts', [
            _node('d', 'comp', 'Each copy', 0.5, 0.0, w=0.5), _node('r', 'med', 'Membership', 0.12, 1.0, w=0.44),
            _node('t', 'med', 'Shared limit', 0.88, 1.0, w=0.44)],
            [_edge('r', 'd', 'dash', 'counts members'), _edge('d', 't', 'arrow', 'admits its share')],
            'an inside with gain'),
        _move('Substrate', 'a shared environment taken as given', [
            _node('r1', 'comp', 'Region 1 nodes', 0.12, 0.0, w=0.44), _node('r2', 'comp', 'Region 2 nodes', 0.88, 0.0, w=0.44),
            _node('os', 'med', 'Update schedule', 0.5, 1.0, l2='an operating system default', w=0.6)],
            [_edge('os', 'r1', 'arrow'), _edge('os', 'r2', 'arrow')], 'more ends, usually unrecorded'),
        _move('Replication', 'one writer becomes three copies', [
            _node('w1', 'comp', 'Copy 1', 0.12, 0.0, w=0.3), _node('w2', 'comp', 'Copy 2', 0.5, 0.0, w=0.3),
            _node('w3', 'comp', 'Copy 3', 0.88, 0.0, w=0.3), _node('rec', 'med', 'Record', 0.5, 1.0)],
            [_edge('w1', 'rec'), _edge('w2', 'rec'), _edge('w3', 'rec')], 'more copies, divergent views'),
        _move('Coexistence', 'two versions run side by side', [
            _node('o', 'comp', 'Old version', 0.12, 0.0), _node('n', 'comp', 'New version', 0.88, 0.0),
            _node('st', 'med', 'One store', 0.5, 1.0, l2='written by both')],
            [_edge('o', 'st'), _edge('n', 'st')], 'two views of one medium'),
        _move('Inherited default', 'the same parties, a new inside', [
            _node('a', 'comp', 'Service A', 0.12, 0.0), _node('b', 'comp', 'Service B', 0.45, 0.0, w=0.3),
            _node('up', 'comp', 'Upstream release', 0.81, 0.0, w=0.39),
            _node('c', 'med', 'Cache', 0.31, 1.0, l2='default size changed', w=0.56)],
            [_edge('a', 'c'), _edge('b', 'c'), _edge('up', 'c', 'dash', 'default')],
            'a changed inside, no new end'),
    ],
    'aria': ('Eight panels, one per genesis move, each drawing the incidence after the move. Pooling: services A and B '
             'share one database, and their two stores are crossed out. Accretion: a producer and a consumer on a '
             'topic, joined by a new consumer. Indirection: a writer writes a log that a reader consumes, and the push '
             'between them is crossed out. Control: each copy counts the members of a membership medium and admits '
             'its share of a shared limit. Substrate: nodes of two regions both read one update schedule, an '
             'operating system default. Replication: three copies of one writer on one record. Coexistence: an old '
             'and a new version write one store. Inherited default: services A and B share a cache whose default size '
             'an upstream release changed, drawn as a dashed line from the release.'),
    'caption': ('Every genesis move adds to a seam, and none takes anything away. Each panel is the incidence after '
                'one move, with what the move replaced crossed out. Seven moves add ends, copies or an inside. The '
                'eighth, an inherited default, leaves every line where it was and changes what the medium does, so a '
                'review that reads the incidence sees no change.'),
}


# Part 2: the read path's condition, its seven settings, and the two the deployment configuration copies.
LOOKBACK_PLACES = {
    'nw': 0.42, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 330,
    'legend': [['comp', 'a component, or a setting'], ['med', 'where the samples are held']],
    'panels': [
        {'title': 'One condition, three places', 'sub': 'every term must cover the cut-off',
         'nodes': [_node('q', 'comp', 'Queriers', 0.14, 0.0, l2='cut-off, two windows', w=0.46),
                   _node('i', 'comp', 'Ingesters', 0.84, 0.0, l2='three windows'),
                   _node('t', 'comp', 'Deployment tooling', 0.84, 1.0, l2='one window', w=0.42),
                   _node('h', 'med', 'Recent samples', 0.58, 0.5, w=0.42),
                   _node('s', 'med', 'Store', 0.14, 1.0, l2='past the cut-off', w=0.42)],
         'edges': [_edge('q', 'h', 'arrow', 'asks'), _edge('i', 'h', 'line', 'holds'), _edge('t', 'h', 'line', 'keeps'),
                   _edge('q', 's', 'arrow')],
         'result': 'no component checks one value against another'},
        {'title': 'What the configuration copies', 'sub': 'raising the lookback moves two terms',
         'nodes': [_node('l', 'comp', 'Lookback', 0.5, 0.0, l2='set by the operator'),
                   _node('dp', 'comp', 'Partition deletion', 0.15, 0.42, w=0.44),
                   _node('ds', 'comp', 'Downscale delay', 0.85, 0.42, w=0.44),
                   _node('ri', 'comp', 'Ingesters\' retention', 0.2, 1.0, l2='stays 13 hours', w=0.55),
                   _node('ti', 'comp', 'Idle timeout', 0.5, 0.74, l2='stays 13 hours', w=0.36),
                   _node('rq', 'comp', 'Queriers\' copy', 0.85, 1.0, l2='stays 13 hours', w=0.44)],
         'edges': [_edge('l', 'dp', 'arrow', 'copied'), _edge('l', 'ds', 'arrow', 'copied')],
         'result': 'three terms stay at 13 hours'},
    ],
    'aria': ('Two panels. First, one condition in three places: the queriers, holding the store cut-off, the lookback '
             'and their copy of the retention, ask for the recent samples, which the ingesters hold under three windows, their '
             'retention, idle timeout and partition deletion delay, and which the deployment tooling keeps through '
             'one, its downscale delay. The queriers ask the store for anything older than the cut-off. Second, what the '
             'deployment configuration copies: the lookback is copied to the partition deletion delay and the '
             'downscale delay. The ingesters\' retention, the idle timeout and the queriers\' copy of the retention '
             'copy nothing and stay at 13 hours.'),
    'caption': ('One condition spans seven settings, and the configuration ties two of them to the lookback. The store '
                'cut-off must not exceed any of the six windows in which a source still holds the recent samples and '
                'the queriers still reach it. Mimir\'s deployment configuration copies the lookback into the partition '
                'deletion and downscale delays, and the other three terms keep their 13 hours whatever the lookback.'),
}


# Part 2: where a heavy read's cost lands, before and after the log.
DECOUPLE = {
    'nw': 0.38, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 320,
    'legend': [['comp', 'a component'], ['med', 'a medium']],
    'panels': [
        {'title': 'A log between writers and ingesters', 'sub': 'the push left the drawing, and the cores did not',
         'nodes': [_node('d', 'comp', 'Distributors', 0.2, 0.0, l2='the log acknowledges', w=0.44),
                   _node('q', 'comp', 'Queriers', 0.82, 0.0, l2='strong reads wait', w=0.39),
                   _node('l', 'med', 'Log', 0.12, 0.62, w=0.24),
                   _node('i', 'comp', 'Ingesters', 0.66, 0.62, l2='consume, serve reads', w=0.44),
                   _node('c', 'med', 'Ingesters\' cores', 0.64, 1.0, w=0.46)],
         'edges': [_edge('d', 'l', 'arrow', 'writes'), _edge('l', 'i', 'arrow', 'consume'),
                   _edge('q', 'i', 'arrow', 'wait for the offset'), _edge('i', 'c')],
         'result': 'heavy reads now slow strong reads, not writes'},
    ],
    'aria': ('One panel. Distributors write to a log that acknowledges them, the ingesters consume the log, and '
             'queriers send strong reads that wait at the ingesters for the offset the log reported. Consuming and '
             'serving reads both run on the ingesters\' cores. Not drawn: in version 5, before the log, the distributors pushed '
             'to the ingesters and waited on the same cores.'),
    'caption': ('Decoupling moves the shared medium, and the cost follows it. In version 5 a push waited on the '
                'ingesters, whose cores also serve heavy reads, so the reads slowed every write. In version 6, drawn '
                'here, the log acknowledges the push, and the reads that must see the latest writes wait for the '
                'ingesters to consume them on the same cores. The interface left the drawing, and the cores stayed '
                'shared.'),
}


# Part 2: the two fixes, and what each leaves.
FIXES2 = {
    'nw': 0.4, 'bp': 700, 'cols': 2, 'nmax': 480, 'ph': 280,
    'legend': [['comp', 'a party, or its copies'], ['med', 'a medium'], ['off', 'removed, or absent from the test'],
               ['dash', 'a party the test leaves out']],
    'panels': [
        {'title': 'Decouple with a queue', 'sub': 'the calls go, a medium of k + j parties comes',
         'nodes': [_node('pr', 'comp', 'Producers', 0.15, 0.0, l2='k of them'),
                   _node('calls', 'comp', 'Direct calls', 0.5, 0.0, l2='one per pair', off=True),
                   _node('co', 'comp', 'Consumers', 0.85, 0.0, l2='j of them'),
                   _node('q', 'med', 'Queue', 0.5, 0.62, l2='stock, delay, order', w=0.5),
                   _node('later', 'comp', 'Later party', 0.85, 1.0, l2='by accretion')],
         'edges': [_edge('pr', 'q', 'arrow'), _edge('q', 'co', 'arrow'), _edge('later', 'q', 'line', 'joins')],
         'result': 'fewer interfaces, one medium that keeps growing'},
        {'title': 'Test the new version alone', 'sub': "the rollout's live set, and what the test lacks",
         'nodes': [_node('o', 'comp', 'Old copies', 0.15, 0.0, off=True), _node('n', 'comp', 'New copies', 0.85, 0.0),
                   _node('st', 'med', 'One store', 0.5, 1.0, l2='old data, absent from the test', w=0.65)],
         'edges': [_edge('o', 'st', 'dash'), _edge('n', 'st')],
         'result': 'the mixed configuration never runs in the test'},
    ],
    'aria': ('Two panels. First, decouple with a queue: k producers and j consumers, with the direct calls between '
             'them, one per pair, crossed out. The producers write a queue that has a stock, a delay and an order, the '
             'consumers read it, and a later party joins the same queue by accretion. Second, test the new version '
             'alone: the rollout runs old and new copies on one store that holds the old version\'s data. The old '
             'copies are crossed out and joined to the store by a dashed line, absent from a test of the new version '
             'alone, and the store\'s old data is marked absent from the test too.'),
    'caption': ('Both fixes are sound for what they target and are judged at one party. A queue removes the calls '
                'from the drawing and adds one medium whose parties are every producer and consumer, with more '
                'joining later. A test of the new version alone leaves the medium unchecked: the rollout runs the old '
                'and new copies on one store that holds the old version\'s data, and the test holds neither the old '
                'copies nor that data, so the mixed configuration the rollout runs never runs in the test.'),
}

# Part 3. Components keep the left column and media the right one in every panel; only what is drawn changes.
_SG_ROW = (('d', 'Distributor', 0.12), ('i', 'Ingester', 0.5), ('q', 'Querier', 0.88))


SERVICEGRAPH = {
    'nw': 0.42, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 280,
    'legend': [['comp', 'a component'], ['med', 'a medium'], ['off', 'a medium no instrument draws'], ['dash', 'a touch no instrument records']],
    'panels': [
        {'title': "Mimir's spans", 'sub': 'a service graph: the calls only',
         'nodes': [_node('d', 'comp', 'Distributor', 0.14, 0.0), _node('q', 'comp', 'Querier', 0.86, 0.0),
                   _node('i', 'comp', 'Ingester', 0.5, 1.0)],
         'edges': [_edge('d', 'i', 'arrow', 'the topic,|as a call'), _edge('q', 'i', 'arrow', 'queries')],
         'result': 'no medium is a node'},
        {'title': 'The register, by instrument', 'sub': 'solid: eBPF draws it, dashed: nothing does',
         'nodes': [_node(i, 'comp', label, x, 0.5) for i, label, x in _SG_ROW]
                  + [_node('t', 'med', 'Kafka topic', 0.31, 1.0, l2='its brokers'),
                     _node('b', 'med', 'Blocks bucket', 0.69, 1.0, l2='its endpoint'),
                     _node('o', 'med', 'Overrides file', 0.5, 0.0, l2='reread from a volume', w=0.5, off=True)],
         'edges': [_edge('d', 't'), _edge('i', 't'), _edge('i', 'b'), _edge('q', 'b'), _edge('d', 'o', 'dash'),
                   _edge('i', 'o', 'dash'), _edge('q', 'o', 'dash')],
         'result': 'four of seven parties seen, the file by none'},
    ],
    'aria': ('Two panels. First, a service graph from Mimir\'s spans: the distributor and the querier above the ingester, '
             'with an arrow from the distributor to the ingester labeled the topic, as a call, because the spans draw '
             'the topic between them as a call, and an arrow from the querier to the ingester for its queries. No medium is drawn. Second, the register for the same three components and '
             'three media, by instrument: the Kafka topic, drawn as its brokers, joined to the distributor and the '
             'ingester, and the blocks bucket, drawn as its endpoint, joined to the ingester and the querier, by solid '
             'lines that eBPF instrumentation draws. The overrides file, reread by every process from a volume, is '
             'crossed out and joined to all three by dashed lines that no instrument draws.'),
    'caption': ('A service graph keeps the components and their calls and drops the media between them. In the '
                'register these three media join seven parties. Mimir\'s spans draw the topic as an arrow from writer '
                'to reader and the bucket and the overrides not at all. eBPF instrumentation brings back the media '
                'behind network calls, the topic\'s brokers and the bucket\'s endpoint, and the overrides file, which '
                'every process rereads from a volume, stays absent from every instrument.'),
}

FIXES3 = {
    'nw': 0.4, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 300,
    'legend': [['comp', 'a component'], ['med', 'a medium'], ['off', 'a medium no fix reaches'], ['dash', 'a touch no fix looks at']],
    'panels': [
        {'title': 'Three fixes, one unit', 'sub': 'each fix counts components',
         'nodes': [_node('a', 'comp', 'Component 1', 0.18, 0.0, l2='its calls traced'),
                   _node('b', 'comp', 'Component 2', 0.18, 0.5, l2='killed in a test'),
                   _node('c', 'comp', 'Component 3', 0.18, 1.0, l2='ranked first'),
                   _node('m', 'med', 'Shared medium', 0.78, 0.5, l2='unseen by all three', w=0.44, off=True)],
         'edges': [_edge('a', 'b', 'arrow', 'a call'), _edge('a', 'm', 'dash'), _edge('b', 'm', 'dash'),
                   _edge('c', 'm', 'dash')],
         'result': 'each fix sees components, never the medium'},
    ],
    'aria': ('One panel. Three components in a column, the first calling the second. Each carries one fix: the '
             'first has its calls traced, the second is killed in a chaos test, and the third is ranked first. Each is '
             'joined by a dashed line to a shared medium, crossed out because none of the three fixes sees it.'),
    'caption': ('Each fix reaches the components and leaves the medium between them unseen. Tracing gives every call a '
                'span, chaos experiments fail one component at a time, and a ranking orders components, so all three '
                'iterate over components and a shared medium is never one of them. No call reaches a file every copy '
                'rereads, none of the experiments slows the cache its parties share, and a ranking of components picks '
                'one of the cache\'s parties, the ruler in every seed of Cairn\'s cache fault.'),
}

# Part 4: a control is a party of its medium. GitHub's cluster with its writers, then with the three controls.
CONTROLPARTY = {
    'nw': 0.36, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 450,
    'legend': [['comp', 'a party'], ['med', 'a medium'], ['arrow', 'writes the medium'],
               ['both', 'senses the medium and acts on it']],
    'panels': [
        {'title': 'mysql1 and its parties', 'sub': 'four GitHub.com services, three controls',
         'nodes': [_node(i, 'comp', label, x, y) for i, label, x, y in
                   (('g', 'Git operations', 0.14, 0.0), ('a', 'Pull requests', 0.14, 0.33),
                    ('x', 'Issues', 0.14, 0.67), ('w', 'Webhooks', 0.14, 1.0))]
                  + [_node('m', 'med', 'mysql1', 0.5, 0.5, l2='MySQL cluster', w=0.32),
                     _node('l', 'comp', 'Connection limit', 0.84, 0.0, l2='reads connections', w=0.38),
                     _node('f', 'comp', 'Failover', 0.84, 0.5, l2='reads health', w=0.38),
                     _node('t', 'comp', 'Webhook throttle', 0.84, 1.0, l2='reads load', w=0.38)],
         'edges': [_edge(i, 'm', 'arrow') for i in 'gaxw'] + [_edge(i, 'm', 'both') for i in 'lft'],
         'result': 'seven parties, three of them controls'},
    ],
    'aria': ('One panel. On the left, four GitHub.com services, git operations, pull requests, issues and webhooks, '
             'each with an arrow to the medium mysql1, a MySQL cluster, in the middle. On the right, three controls '
             'joined to it by edges with arrowheads at both ends: the connection limit, which reads connections, the '
             'failover, which reads health, and the webhook throttle, which reads load.'),
    'caption': ('A control reads a medium and acts on it, so it is a party like the services that write. mysql1 began '
                'as the main MySQL cluster of GitHub.com and held much of the site\'s data. In March 2022 several of '
                'the site\'s services still shared it. When it stopped taking '
                'writes, every service drawn on the left failed with it, git operations included. Three controls each read its state and changed what every '
                'writer saw. The connection limit refused new connections, the failover moved every connection at '
                'once, and the webhook throttle held back one service.'),
}


# Part 4: three fixes that add a party, each drawn as the incidence after the fix.
FIXES4 = {
    'nw': 0.42, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 280,
    'legend': [['comp', 'a party'], ['med', 'a medium'], ['both', 'senses the medium and acts on it'], ['dash', 'a loop through another control']],
    'panels': [
        {'title': 'Pool the controllers', 'sub': 'one limit shared by the copies',
         'nodes': [_node('c', 'comp', 'Controller copies', 0.15, 0.5, l2='a floor each', w=0.46),
                   _node('p', 'med', 'Pooled limit', 0.85, 0.0, l2='a new medium'),
                   _node('q', 'med', 'Shared queue', 0.85, 1.0, l2='holds every floor')],
         'edges': [_edge('c', 'p', 'both'), _edge('c', 'q', 'arrow')],
         'result': 'a new medium, the floors in place'},
        {'title': 'Add another control', 'sub': 'a control on the control',
         'nodes': [_node('l', 'comp', 'Control', 0.15, 0.0, l2='in place'),
                   _node('f', 'comp', 'New control', 0.2, 1.0, l2='added after an outage', w=0.47),
                   _node('m', 'med', 'Medium', 0.85, 0.5)],
         'edges': [_edge('l', 'm', 'both'), _edge('f', 'm', 'both'), _edge('l', 'f', 'dash', 'a loop|through it')],
         'result': 'one more party, one more loop'},
        {'title': "Hand it to the medium's team", 'sub': 'the team that runs the servers',
         'nodes': [_node('d', 'comp', "Medium's team", 0.15, 0.0, l2='sees its servers'),
                   _node('p', 'comp', 'Parties', 0.15, 1.0, l2='set their own load'),
                   _node('m', 'med', 'Medium', 0.85, 0.5, l2='the load unseen')],
         'edges': [_edge('d', 'm', 'both'), _edge('p', 'm', 'arrow')],
         'result': 'a title without the total'},
    ],
    'aria': ('Three panels. First, pool the controllers: copies of one controller, each with a floor, joined both ways '
             'to a pooled limit, a new medium, and with an arrow to the shared queue, which still holds every floor. '
             'Second, add another control: a control in place and a new one added after an outage, each joined both '
             'ways to the medium, with a dashed line between them for the loop through it. Third, hand it to the '
             'medium\'s team: the team, which sees its servers, joined both ways to the medium, and the parties, which '
             'set their own load, with an arrow to it.'),
    'caption': ('Each fix adds a party or names one, and the total on the medium stays where it was. A pooled limit is '
                'a new medium whose share each copy has to count, and every copy still holds its floor in the queue. A '
                'control added after an outage is one more party of the same medium, with a loop through every control '
                'already there. Handing the seam to the team that runs the medium gives it the servers, and the load '
                'stays with the products.'),
}

DIAGRAMS = {'triangle': TRIANGLE, 'record': RECORD, 'bucket': BUCKET, 'masking': MASKING, 'copies': COPIES,
            'grain': GRAIN, 'wired': WIRED, 'medium': MEDIUM, 'order': ORDER, 'bulkhead': BULKHEAD,
            'migrations': MIGRATIONS, 'latent': LATENT, 'loops': LOOPS, 'gauge': GAUGE, 'overflow': OVERFLOW,
            'ledger': LEDGER, 'arbiter': ARBITER, 'assertion': ASSERTION, 'weakpoint': WEAKPOINT,
            'genesis': GENESIS, 'lookback_places': LOOKBACK_PLACES, 'decouple': DECOUPLE, 'fixes2': FIXES2,
            'servicegraph': SERVICEGRAPH, 'fixes3': FIXES3,
            'controlparty': CONTROLPARTY, 'fixes4': FIXES4}
CROSSING = {'controlparty', 'fixes4', 'servicegraph', 'fixes3', 'genesis', 'lookback_places', 'decouple', 'fixes2', 'migrations', 'latent', 'loops', 'gauge', 'overflow', 'ledger', 'arbiter', 'assertion', 'weakpoint'}


def block(name: str) -> str:
    """The post's HTML for one diagram: a canvas, the engine with the diagram's spec, and its caption."""
    d = DIAGRAMS[name]
    spec = {k: v for k, v in d.items() if k not in ('aria', 'caption')}
    head = ("(function(){\nvar cv=document.getElementById('diagram-%s');if(!cv)return;var ctx=cv.getContext('2d');"
            'var G=%s;\n' % (name, json.dumps(spec, separators=(',', ':'), ensure_ascii=False)))
    return ('<div style="margin:1.5em 0;">\n<canvas id="diagram-%s" role="img" aria-label="%s" '
            'style="width:100%%;display:block;"></canvas>\n<script>\n%s%s\n})();\n</script>\n'
            '<figcaption>%s</figcaption>\n</div>' % (name, d['aria'], head, ENGINE2 if name in CROSSING else ENGINE, d['caption']))
