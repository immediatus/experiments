"""Part 1's three diagrams, as small multiples drawn by one canvas engine.

Each diagram is a few panels of the same kind of picture: components as boxes, media as capsules, and the edges
between them, typed by what they carry. Positions are fractions of a panel's drawing area, so a node keeps its
place across panels and across screen widths; panels sit side by side on a wide screen and stack on a narrow one.

- triangle: three pairwise queues, one shared queue, and the drawing of arrows both project to (Proposition 1).
- record: the DynamoDB opener as usually drawn, and with the endpoint's record drawn as a node.
- bucket: Mimir 3.2.7's blocks bucket as a request-flow view needs it, and as its register entry, from T1.

  DIAGRAMS: name -> spec;  block(name) -> the post's HTML for one diagram (canvas, script, caption)
"""
from __future__ import annotations

import json

ENGINE = r"""var dark=function(){return window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches;};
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
p.nodes.forEach(function(n){var b=B[n.id],med=n.k==='med';rr(b.cx-b.w/2,b.cy-b.h/2,b.w,b.h,med?b.h/2:6);ctx.fillStyle=med?P.medFill:P.compFill;ctx.fill();ctx.lineWidth=med?2.2:1.6;ctx.strokeStyle=med?P.med:P.comp;ctx.stroke();
if(n.l2){T(n.label,b.cx,b.cy-8,'center',P.ink,b.f1);T(n.l2,b.cx,b.cy+9,'center',P.sub,b.f2);}else{T(n.label,b.cx,b.cy,'center',P.ink,b.f1);}});
labels.forEach(function(l){var lines=l[0].split('|'),f=F(11,false);ctx.font=f;var w=0;lines.forEach(function(s){w=Math.max(w,ctx.measureText(s).width);});var h=14*lines.length;ctx.fillStyle=P.bg;ctx.fillRect(l[1]-w/2-3,l[2]-h/2-1,w+6,h+2);lines.forEach(function(s,k){T(s,l[1],l[2]-h/2+7+14*k,'center',P.sub,f);});});
T(p.result,px+pw/2,py+ph-10,'center',P.ink,fit(p.result,pw-8,12,true));}
function legend(y,W,pad,P,dry){var x=pad,rows=1;G.legend.forEach(function(it){var f=F(11,false);ctx.font=f;var tw=ctx.measureText(it[1]).width;if(x>pad&&x+28+tw>W-pad){x=pad;y+=20;rows++;}if(!dry){var med=it[0]==='med';rr(x,y-7,22,14,med?7:3);ctx.fillStyle=med?P.medFill:P.compFill;ctx.fill();ctx.lineWidth=med?2:1.4;ctx.strokeStyle=med?P.med:P.comp;ctx.stroke();T(it[1],x+28,y,'left',P.sub,f);}x+=28+tw+18;});return rows;}
function draw(){var W=cv.clientWidth;if(W<10)return;var P=pal(),pad=8,gap=18,n=G.panels.length,cols=W>=G.bp?Math.min(n,G.cols):1,rows=Math.ceil(n/cols);
var pw=cols>1?(W-2*pad-(cols-1)*gap)/cols:Math.min(W-2*pad,G.nmax),ph=G.ph;
var lh=20*legend(0,W,pad,P,true);var H=rows*ph+(rows-1)*gap+lh+14;cv.style.height=H+'px';if(cv.clientHeight&&cv.clientHeight!==H){cv.style.height=(2*H-cv.clientHeight)+'px';}
var dpr=window.devicePixelRatio||1;cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr);ctx.setTransform(cv.width/W,0,0,cv.height/H,0,0);ctx.fillStyle=P.bg;ctx.fillRect(0,0,W,H);
for(var i=0;i<n;i++){var c=i%cols,r=Math.floor(i/cols),px=cols>1?pad+c*(pw+gap):(W-pw)/2,py=r*(ph+gap);
if(i>0){ctx.fillStyle=P.rule;if(c>0)ctx.fillRect(Math.round(px-gap/2),8,1,ph-8);else ctx.fillRect(pad,Math.round(py-gap/2),W-2*pad,1);}panel(i,px,py,pw,ph,P);}
legend(rows*ph+(rows-1)*gap+12,W,pad,P,false);}
if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',draw);}else{draw();}
window.addEventListener('load',draw);window.addEventListener('resize',draw);
var mq=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)');if(mq&&mq.addEventListener){mq.addEventListener('change',draw);}"""


def _node(i, k, label, x, y, **kw):
    return {'id': i, 'k': k, 'label': label, 'x': x, 'y': y, **kw}


def _edge(a, b, k='line', label='', **kw):
    return {'a': a, 'b': b, 'k': k, 'label': label, **kw}


# Services A, B and C keep one place in every panel; only the media change.
_A, _B, _C = (0.15, 0.12), (0.85, 0.12), (0.5, 0.9)


def _services():
    return [_node('a', 'comp', 'Service A', *_A), _node('b', 'comp', 'Service B', *_B),
            _node('c', 'comp', 'Service C', *_C)]


TRIANGLE = {
    'nw': 0.36, 'bp': 600, 'cols': 3, 'nmax': 380, 'ph': 230,
    'legend': [['comp', 'a service'], ['med', 'a queue, drawn as a node']],
    'panels': [
        {'title': 'Three queues, one per pair', 'sub': 'a burst fills only the queues it writes',
         'nodes': _services() + [_node('ab', 'med', 'AB', 0.5, 0.12), _node('bc', 'med', 'BC', 0.675, 0.51),
                                 _node('ac', 'med', 'AC', 0.325, 0.51)],
         'edges': [_edge('a', 'ab'), _edge('ab', 'b'), _edge('b', 'bc'), _edge('bc', 'c'), _edge('a', 'ac'),
                   _edge('ac', 'c')],
         'result': '3 media, each shared by 2'},
        {'title': 'One queue shared by all three', 'sub': 'a burst fills the queue all three depend on',
         'nodes': _services() + [_node('abc', 'med', 'ABC', 0.5, 0.42)],
         'edges': [_edge('a', 'abc'), _edge('b', 'abc'), _edge('c', 'abc')],
         'result': '1 medium, shared by 3'},
        {'title': 'The drawing of arrows for both', 'sub': 'a line wherever two services share a queue',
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
                   _node('rec', 'med', "The endpoint's record", 0.5, 0.76, l2='inside: plan generations in order',
                         w=0.66),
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
             'three copies of the Enactor, in zones 1, 2 and 3. Each copy checks, then writes, one node, the '
             "endpoint's record, whose inside is the plan generations in order. Route53 serves the record."),
    'caption': ('The arrow into Route53 is all the usual drawing shows of the record, and it is true. The figure shows '
                'the same system twice, once as boxes and calls and once with the endpoint\'s record drawn as a node. '
                'The record has two components, the Enactor that writes it and Route53 that serves it, so a drawing '
                'of arrows keeps its ends. It drops the rest: three copies of the Enactor, one per Availability Zone, '
                'each checking the record and then writing it, and an inside, the order of plan generations every '
                'write is meant to respect. Drawn from AWS\'s public summary. Reading the applied plan and the plans '
                'the clean-up deletes as one record is this post\'s.'),
}

BUCKET = {
    'nw': 0.3, 'bp': 10000, 'cols': 1, 'nmax': 560, 'ph': 340,
    'legend': [['comp', 'a component, with its copies'], ['med', 'a medium']],
    'panels': [
        {'title': 'As drawn for request flow', 'sub': 'the parties the official drawings join to the bucket',
         'nodes': [_node('i', 'comp', 'Ingesters', 0.22, 0.0, party='ingester'),
                   _node('k', 'comp', 'Compactor', 0.78, 0.0, party='compactor'),
                   _node('o', 'med', 'Blocks bucket', 0.5, 0.5, w=0.5),
                   _node('s', 'comp', 'Store-gateways', 0.17, 1.0, party='store-gateway')],
         'edges': [_edge('i', 'o'), _edge('k', 'o'), _edge('o', 's')],
         'result': '3 parties, joined without roles or copies'},
        {'title': 'The register entry', 'sub': 'Mimir 3.2.7, read from its source and rendered deployment',
         'nodes': [_node('i', 'comp', 'Ingester', 0.22, 0.0, l2='3 copies', party='ingester'),
                   _node('k', 'comp', 'Compactor', 0.78, 0.0, l2='1 copy', party='compactor'),
                   _node('o', 'med', 'Blocks bucket', 0.5, 0.5, l2='5 components, 19 processes', w=0.5),
                   _node('s', 'comp', 'Store-gateway', 0.17, 1.0, l2='3 copies', party='store-gateway'),
                   _node('q', 'comp', 'Querier', 0.5, 1.0, l2='6 copies', party='querier'),
                   _node('rq', 'comp', "Ruler's querier", 0.83, 1.0, l2='6 copies', party='ruler-querier')],
         'edges': [_edge('i', 'o', 'arrow', 'append|blocks', roles=['write'], t=0.42),
                   _edge('k', 'o', 'both', 'compact, rewrite index,|mark, delete, retention',
                         roles=['read', 'write', 'control'], t=0.42),
                   _edge('o', 's', 'arrow', 'read|blocks', roles=['read'], t=0.58),
                   _edge('o', 'q', 'arrow', 'read|the index', roles=['read'], t=0.58),
                   _edge('o', 'rq', 'arrow', 'read|the index', roles=['read'], t=0.58)],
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
_D, _I, _Q, _S = (0.13, 0.08), (0.87, 0.08), (0.13, 0.92), (0.87, 0.92)


def _four():
    return [_node('d', 'comp', 'Distributor', *_D, party='distributor'),
            _node('i', 'comp', 'Ingester', *_I, party='ingester'),
            _node('q', 'comp', 'Querier', *_Q, party='querier'),
            _node('s', 'comp', 'Store-gateway', *_S, party='store-gateway')]


_OV = _node('ov', 'med', 'Runtime overrides', 0.5, 0.3, w=0.42, medium='overrides:/etc/mimir/overrides.yaml')
MASKING = {
    'nw': 0.34, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 300,
    'legend': [['comp', 'a component'], ['med', 'a shared medium, drawn as a node']],
    'panels': [
        {'title': 'Two media', 'sub': 'the overrides, and the blocks bucket',
         'nodes': _four() + [_OV, _node('bk', 'med', 'Blocks bucket', 0.5, 0.7, w=0.36, medium='bucket:blocks-bucket')],
         'edges': [_edge(c, 'ov') for c in 'diqs'] + [_edge(c, 'bk') for c in 'iqs'],
         'result': 'two media, six pairs joined'},
        {'title': 'One medium', 'sub': 'the bucket removed',
         'nodes': _four() + [_OV],
         'edges': [_edge(c, 'ov') for c in 'diqs'],
         'result': 'one medium, the same six pairs'},
        {'title': 'The drawing of arrows', 'sub': 'for either system',
         'nodes': _four(),
         'edges': [_edge(a, b) for a, b in ('di', 'dq', 'ds', 'iq', 'is', 'qs')],
         'result': 'six arrows, and the bucket left no mark'},
    ],
    'aria': ('Three panels with the distributor, the ingester, the querier and the store-gateway in the same places. '
             'First: the runtime overrides joined to all four, and the blocks bucket joined to the ingester, the querier '
             'and the store-gateway. Second: the runtime overrides alone, joined to all four. Third: the drawing of '
             'arrows, a line between every two of the four, the same six lines for both systems.'),
    'caption': ('A medium can vanish and leave the drawing as it was. The figure takes four of Mimir 3.2.7\'s '
                'components and two of the media they share, as measured. The overrides join all four, so every pair '
                'the bucket joins is already joined, and the drawing of arrows is the same six lines with the bucket '
                'or without it. In the whole deployment eight of the eleven media of two or more components are '
                'masked this way, the blocks bucket and the Kafka topic among them.'),
}

# One more querier (Mimir 3.2.7, T1): every medium the querier touches gains one process.
_RING = [(0.17, 0.0), (0.83, 0.0), (0.17, 0.33), (0.83, 0.33), (0.17, 0.67), (0.83, 0.67), (0.17, 1.0), (0.83, 1.0), (0.5, 1.0)]  # two columns around the querier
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
    'nw': 0.3, 'bp': 10000, 'cols': 1, 'nmax': 640, 'ph': 430,
    'legend': [['comp', 'the querier'], ['med', 'a medium it touches']],
    'panels': [
        {'title': 'One more querier', 'sub': 'Mimir 3.2.7, the media the querier touches',
         'nodes': [_node('q', 'comp', 'Querier', 0.5, 0.42, l2='6 to 7 copies', party='querier')] +
                  [_node('m%d' % k, 'med', label, x, y, l2='%d to %d processes' % (n, n + 1), medium=m)
                   for k, ((m, label, n), (x, y)) in enumerate(zip(_QMEDIA, _RING))],
         'edges': [_edge('q', 'm%d' % k) for k in range(len(_QMEDIA))],
         'result': 'nine media gain a process, and no drawing gains a line'},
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
    'nw': 0.34, 'bp': 700, 'cols': 2, 'nmax': 380, 'ph': 360,
    'legend': [['comp', 'a box of the middle drawing'], ['med', 'a medium it shares']],
    'panels': [
        {'title': 'Read, write, backend', 'sub': 'the media that now sit at two boxes',
         'nodes': [_node('r', 'comp', 'Read', 0.1, 0.5), _node('b', 'comp', 'Backend', 0.9, 0.5)] +
                  [_node('g%d' % k, 'med', label, 0.5, y, l2='%d processes' % n, medium=m, w=0.44)
                   for k, ((m, label, n), y) in enumerate(zip(_GMEDIA, (0.0, 0.33, 0.67, 1.0)))],
         'edges': [_edge(x, 'g%d' % k) for k in range(4) for x in 'rb'],
         'result': 'four media, each between the same two boxes'},
        {'title': 'As the middle drawing can show them', 'sub': 'one arrow between the two boxes',
         'nodes': [_node('r', 'comp', 'Read', 0.1, 0.5), _node('b', 'comp', 'Backend', 0.9, 0.5)],
         'edges': [_edge('r', 'b', 'line', '10 media, 35 processes')],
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

# Tally v4's ruler (T2): the media it touched in 28 simulated hours, and the bucket it is wired to and never read.
WIRED = {
    'nw': 0.3, 'bp': 10000, 'cols': 1, 'nmax': 640, 'ph': 380,
    'legend': [['comp', 'the ruler'], ['med', 'a medium']],
    'panels': [
        {'title': "Tally v4's ruler", 'sub': 'solid: touched in the run, dashed: wired and never touched',
         'nodes': [_node('r', 'comp', 'Ruler', 0.5, 0.5, l2='2 copies'),
                   _node('ir', 'med', 'Ingester ring', 0.2, 0.0, l2='read', medium='kv:collectors/ring'),
                   _node('mc', 'med', 'Metadata cache', 0.8, 0.0, l2='read, write', medium='cache:metadata-cache'),
                   _node('sg', 'med', 'Store-gateway ring', 0.17, 0.5, l2='read', medium='kv:store-gateway', w=0.32),
                   _node('rr', 'med', "Ruler's ring", 0.84, 0.5, l2='read, write', medium='kv:ruler'),
                   _node('rb', 'med', 'Rules bucket', 0.2, 1.0, l2='read', medium='bucket:s3-rules'),
                   _node('bb', 'med', 'Blocks bucket', 0.8, 1.0, l2='wired, never read', medium='bucket:s3')],
         'edges': [_edge('r', m) for m in ('ir', 'mc', 'sg', 'rr', 'rb')] + [_edge('r', 'bb', 'dash')],
         'result': 'five media touched, the blocks bucket wired and idle'},
    ],
    'aria': ("One panel. Tally v4's ruler, 2 copies, at the center. Solid lines to the media it touched over 28 "
             "simulated hours: the ingester ring (read), the metadata cache (read and write), the store-gateway ring "
             "(read), the ruler's ring (read and write) and the rules bucket (read). A dashed line to the blocks bucket, "
             'labeled wired: the ruler is wired to it and never touched it.'),
    'caption': ('Configuration and a run disagree about who shares the bucket. Over 28 simulated hours Tally\'s '
                'fourth-version ruler touched five media and never the blocks bucket it is wired to, because a rule '
                'looks back five minutes and that data lives in the ingesters. A register built from configuration '
                'would list the ruler as a party of the bucket, and one built from calls would miss it. The register keeps '
                'both, tagged.'),
}

# Definition 3: copies that see one stock after a delay and write it, a drain set by the stock, and an overflow.
MEDIUM = {
    'nw': 0.3, 'bp': 10000, 'cols': 1, 'nmax': 640, 'ph': 360,
    'legend': [['comp', 'a copy, or the drain'], ['med', 'the stock, or its overflow']],
    'panels': [
        {'title': 'One medium, from inside', 'sub': 'each copy writes the stock and sees it late',
         'nodes': [_node('c1', 'comp', 'Copy 1', 0.17, 0.0, l2='its own view, delay, policy'),
                   _node('c2', 'comp', 'Copy 2', 0.17, 0.5, l2='its own view, delay, policy'),
                   _node('c3', 'comp', 'Copy n', 0.17, 1.0, l2='its own view, delay, policy'),
                   _node('x', 'med', 'The stock', 0.56, 0.5, l2='up to its capacity', w=0.3),
                   _node('mu', 'comp', 'Drain', 0.88, 0.5, l2='a rate set by the stock', w=0.22),
                   _node('o', 'med', 'Overflow', 0.56, 1.0, l2='dropped, retried or held', w=0.3)],
         'edges': [_edge('c1', 'x', 'both'),
                   _edge('c2', 'x', 'both'),
                   _edge('c3', 'x', 'both'),
                   _edge('x', 'mu', 'arrow'), _edge('x', 'o', 'arrow', 'at capacity')],
         'result': 'n views of one stock, each late by a different delay'},
    ],
    'aria': ('One panel. Three copies on the left, labeled copy 1, copy 2 and copy n, each with its own view, delay '
             'and policy, and each joined to the stock in the middle by a two-headed line: it writes the stock and sees '
             'it late. The stock, up to its capacity, drains to the right at a rate the stock sets, and at capacity '
             'spills into an overflow below, which is dropped, retried or held.'),
    'caption': ('Each copy sees the medium as it was at a different moment. Definition 3 drawn: each copy writes one stock, '
                'sees it through its own view after its own delay, and acts through its own policy. The '
                'stock drains at a rate it sets itself, and what arrives at capacity overflows. Each element is the home of one kind of seam, and the number of copies is the arity.'),
}

# Three designs that remove an order seam, beside the check-then-write they replace.
_C1, _C2 = (0.15, 0.05), (0.85, 0.05)


def _two():
    return [_node('c1', 'comp', 'Copy', *_C1, l2='one'), _node('c2', 'comp', 'Copy', *_C2, l2='two')]


ORDER = {
    'nw': 0.34, 'bp': 700, 'cols': 2, 'nmax': 380, 'ph': 300,
    'legend': [['comp', 'a copy, or the sequencer'], ['med', 'the shared record']],
    'panels': [
        {'title': 'Check, then write', 'sub': 'each decides on a view, writes later',
         'nodes': _two() + [_node('r', 'med', 'Record', 0.5, 0.95)],
         'edges': [_edge('r', 'c1', 'dash', 'view'), _edge('c2', 'r', 'arrow', 'write', t=0.55),
                   _edge('c1', 'c2', 'line', 'no order between them')],
         'result': 'the order is whatever timing gives'},
        {'title': 'One sequencer', 'sub': 'a single holder orders every write',
         'nodes': _two() + [_node('s', 'comp', 'Sequencer', 0.5, 0.5, l2='leader, lock, token'),
                            _node('r', 'med', 'Record', 0.5, 0.95)],
         'edges': [_edge('c1', 's', 'arrow'), _edge('c2', 's', 'arrow'), _edge('s', 'r', 'arrow', 'in order')],
         'result': 'one order, at the cost of one holder'},
        {'title': 'Writes that commute', 'sub': 'a merge whose result ignores arrival',
         'nodes': _two() + [_node('r', 'med', 'Record', 0.5, 0.95, l2='keeps the newer generation', w=0.56)],
         'edges': [_edge('c1', 'r', 'arrow', 'merge'), _edge('c2', 'r', 'arrow', 'merge')],
         'result': 'any order, the same record'},
        {'title': 'Check inside the write', 'sub': 'the condition reads the record itself',
         'nodes': _two() + [_node('r', 'med', 'Record', 0.5, 0.95, l2='tested and written in one step', w=0.56)],
         'edges': [_edge('c1', 'r', 'arrow', 'compare-and-swap'), _edge('c2', 'r', 'arrow', 'compare-and-swap')],
         'result': 'no view between the check and the write'},
    ],
    'aria': ('Four panels, with two copies of one component in the same places above a shared record. First, check '
             'then write: one copy reads the record through a dashed, delayed view, the other writes it, and nothing '
             'orders the two. Second, one sequencer: both copies send their writes to a sequencer, a leader, lock or '
             'token, which writes the record in order. Third, writes that commute: both copies merge into the record, '
             'which keeps the newer generation. Fourth, check inside the write: both copies write by '
             'compare-and-swap, tested and written in one step.'),
    'caption': ('An order seam closes when nothing stands between the check and the write. The first panel is the '
                'check-then-write of the DynamoDB record: a decision taken on a delayed view and a write that lands '
                'later. The other three remove the seam in the three ways the text names. A sequencer gives every '
                'write one order, as the single token of a single-track railway does. A merge that keeps the newer '
                'generation makes the order irrelevant. A compare-and-swap tests the record itself, which is how '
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
        {'title': 'A share per tenant', 'sub': 'Mimir: at most 100 outstanding per tenant',
         'nodes': [_node('a', 'comp', 'Tenant A', 0.12, 0.0, l2='bursting'), _node('b', 'comp', 'Tenant B', 0.5, 0.0),
                   _node('c', 'comp', 'Tenant C', 0.88, 0.0),
                   _node('sa', 'med', 'Share A', 0.12, 0.5, l2='full, refusing'), _node('sb', 'med', 'Share B', 0.5, 0.5),
                   _node('sc', 'med', 'Share C', 0.88, 0.5), _node('w', 'comp', 'Queriers', 0.5, 1.0)],
         'edges': [_edge('a', 'sa', 'arrow', 'burst'), _edge('b', 'sb', 'arrow'), _edge('c', 'sc', 'arrow'),
                   _edge('sa', 'w', 'arrow'), _edge('sb', 'w', 'arrow'), _edge('sc', 'w', 'arrow')],
         'result': "A's burst fills A's share, and the queriers stay shared"},
        {'title': 'Shuffle shards', 'sub': 'each tenant on two of four queriers, Q1 to Q4',
         'nodes': [_node('a', 'comp', 'Tenant A', 0.12, 0.0, l2='bursting'), _node('b', 'comp', 'Tenant B', 0.5, 0.0),
                   _node('c', 'comp', 'Tenant C', 0.88, 0.0)] +
                  [_node('q%d' % k, 'comp', 'Q%d' % k, x, 1.0, w=0.16) for k, x in ((1, 0.1), (2, 0.37), (3, 0.63), (4, 0.9))],
         'edges': [_edge('a', 'q1', 'arrow'), _edge('a', 'q2', 'arrow'), _edge('b', 'q2', 'arrow'),
                   _edge('b', 'q3', 'arrow'), _edge('c', 'q3', 'arrow'), _edge('c', 'q4', 'arrow')],
         'result': "A's burst reaches half the queriers, and B keeps one"},
    ],
    'aria': ('Three panels. First, one shared stock: tenants A, B and C send requests into one queue, served by the '
             'queriers. Tenant A is bursting and fills the queue all three wait in. Second, a share per tenant: each '
             "tenant has its own share of the queue, at most 100 outstanding requests in Mimir. A's share is full and "
             'refusing, B and C are served, and the queriers behind the shares are still shared. Third, shuffle '
             'shards: four queriers, and each tenant sends to two of them: A to queriers 1 and 2, B to 2 and 3, C to 3 '
             'and 4, so any two tenants share at most one querier.'),
    'caption': ('A bulkhead turns one shared stock into shares. With one queue, a burst from one tenant fills the '
                'stock every tenant waits in, and a trap triggered there holds every tenant. With a share per tenant, '
                'as Mimir\'s query-scheduler bounds each tenant to 100 outstanding requests per scheduler, the burst '
                'fills its own share and is refused there. The queriers behind the shares are still one shared medium. '
                'Shuffle sharding, which Mimir also offers, splits them too: each tenant reaches a few queriers, chosen '
                'so that two tenants rarely share many, and a burst reaches only its own few.'),
}

# Part 2: a node may be crossed out in place, a configuration that breaks the medium's condition. Part 1's blocks
# keep ENGINE byte for byte, so the crossing is a derived engine used by Part 2's diagrams alone.
def _derive(engine):
    swaps = [
        ("ctx.lineWidth=med?2.2:1.6;ctx.strokeStyle=med?P.med:P.comp;ctx.stroke();",
         "ctx.lineWidth=med?2.2:1.6;ctx.strokeStyle=med?P.med:(n.off?P.sub:P.comp);ctx.setLineDash(n.off?[4,3]:[]);"
         "ctx.stroke();ctx.setLineDash([]);"),
        ("else{T(n.label,b.cx,b.cy,'center',P.ink,b.f1);}});",
         "else{T(n.label,b.cx,b.cy,'center',P.ink,b.f1);}if(n.off){ctx.strokeStyle=P.sub;ctx.lineWidth=1.4;"
         "ctx.beginPath();ctx.moveTo(b.cx-b.w/2+5,b.cy+b.h/2-5);ctx.lineTo(b.cx+b.w/2-5,b.cy-b.h/2+5);ctx.stroke();}});"),
        ("var med=it[0]==='med';rr(x,y-7,22,14,med?7:3);",
         "var med=it[0]==='med',off=it[0]==='off';rr(x,y-7,22,14,med?7:3);"),
        ("ctx.lineWidth=med?2:1.4;ctx.strokeStyle=med?P.med:P.comp;ctx.stroke();",
         "ctx.lineWidth=med?2:1.4;ctx.strokeStyle=med?P.med:(off?P.sub:P.comp);ctx.setLineDash(off?[4,3]:[]);"
         "ctx.stroke();ctx.setLineDash([]);if(off){ctx.beginPath();ctx.moveTo(x+4,y+5);ctx.lineTo(x+18,y-5);ctx.stroke();}"),
    ]
    for old, new in swaps:
        assert engine.count(old) == 1, old
        engine = engine.replace(old, new)
    return engine


ENGINE2 = _derive(ENGINE)
_CORNER = {'oo': (0.0, 0.0), 'no': (1.0, 0.0), 'on': (0.0, 1.0), 'nn': (1.0, 1.0)}


def _cfg(i, a, b, **kw):
    """A configuration: the first party's value over the second party's, at its corner of the square."""
    x, y = _CORNER[i]
    return _node(i, 'comp', a, x, y, l2=b, **kw)


MIGRATIONS = {
    'nw': 0.42, 'bp': 900, 'cols': 3, 'nmax': 400, 'ph': 340,
    'legend': [['comp', 'a configuration the condition holds on'], ['off', 'a mixed configuration that breaks it'],
               ['med', 'a third value, outside old and new']],
    'panels': [
        {'title': 'Rings: consensus store to gossip', 'sub': 'copies of every ring client, switching one by one',
         'nodes': [_cfg('oo', 'some: Consul', 'rest: Consul'), _cfg('no', 'some: gossip', 'rest: Consul', off=True),
                   _cfg('on', 'some: Consul', 'rest: gossip', off=True), _cfg('nn', 'some: gossip', 'rest: gossip'),
                   _node('m1', 'med', 'multi store', 0.5, 0.36, l2='Consul primary, mirrored'),
                   _node('m2', 'med', 'multi store', 0.5, 0.68, l2='gossip primary, mirrored')],
         'edges': [_edge('oo', 'm1', 'arrow', 'mirror on'), _edge('m1', 'm2', 'arrow', 'switch primary'),
                   _edge('m2', 'nn', 'arrow', 'mirror off')],
         'result': 'two stores split the ring, so a mirror'},
        {'title': 'Shuffle sharding, enabled', 'sub': 'writers place samples, readers ask ingesters',
         'nodes': [_cfg('oo', 'writers: all', 'readers: all'), _cfg('no', 'writers: shards', 'readers: all'),
                   _cfg('on', 'writers: all', 'readers: shards', off=True), _cfg('nn', 'writers: shards', 'readers: shards')],
         'edges': [_edge('oo', 'no', 'arrow', 'writers'), _edge('no', 'nn', 'arrow', 'readers after|13 h, stated')],
         'result': 'one mixed configuration holds, so an order and a wait'},
        {'title': 'Ingest storage, in place', 'sub': 'writers send samples, queriers ask ingesters',
         'nodes': [_cfg('oo', 'writes: classic', 'reads: classic'), _cfg('no', 'writes: log', 'reads: classic', off=True),
                   _cfg('on', 'writes: classic', 'reads: partitions', off=True), _cfg('nn', 'writes: log', 'reads: partitions'),
                   _node('m1', 'med', 'writes: both', 0.5, 0.36, l2='reads: classic'),
                   _node('m2', 'med', 'writes: both', 0.5, 0.68, l2='reads: partitions')],
         'edges': [_edge('oo', 'm1', 'arrow', 'dual write'), _edge('m1', 'm2', 'arrow', 'reads after 12 h, not stated'),
                   _edge('m2', 'nn', 'arrow', 'classic off')],
         'result': 'both mixed configurations fail, so a dual write'},
    ],
    'aria': ('Three panels, each a square of four configurations of two parties, old values at the top left and new '
             'values at the bottom right, with the procedure drawn as arrows. Rings moving from Consul to gossip: the '
             'two mixed configurations, some copies on each store, are crossed out, and the path runs through two '
             'multi store configurations, first with Consul as primary and writes mirrored, then with gossip as '
             'primary, and ends with the mirror off. Shuffle sharding enabled: only readers on shards with writers on '
             'every ingester is crossed out, and the path switches the writers first and the readers 13 hours later, '
             'a wait the documentation states. Ingest storage in place: both mixed configurations are crossed out, and the path '
             'runs through writes to both paths with reads on classic ingesters, then moves reads to the partitions '
             '12 hours later, a wait the procedure does not state, and ends with the classic path off.'),
    'caption': ('Mimir\'s three documented migrations have one shape. Each panel is a change of two parties, drawn as '
                'the four configurations of their old and new values, with a mixed configuration crossed out where it '
                'breaks the condition the medium needs. Where both mixed configurations are crossed out, the procedure '
                'passes through a value outside old and new, the mirror of the ring stores or the dual write of '
                'ingest storage. Where one holds, it is an order, writers first. The waits on the arrows are the '
                'lifetimes of the data the condition reads, and the in-place migration states its switches without '
                'the 12-hour wait.'),
}

# Parts 3 and 4: one diagram per pattern, and Proposition 4's graph, drawn by the derived engine.
_LC, _LD, _AC, _AD = (0.12, 0.0), (0.88, 0.0), (0.12, 0.55), (0.88, 0.55)

LATENT = {
    'nw': 0.42, 'bp': 700, 'cols': 3, 'nmax': 400, 'ph': 320,
    'legend': [['comp', 'a measured variable'], ['med', "the medium's state"], ['off', 'a variable the data lacks']],
    'panels': [
        {'title': 'The system', 'sub': 'Definition 7: one state, two parties',
         'nodes': [_node('lc', 'comp', 'Load on c', *_LC), _node('ld', 'comp', 'Load on d', *_LD),
                   _node('ac', 'comp', 'Anomaly of c', *_AC), _node('ad', 'comp', 'Anomaly of d', *_AD),
                   _node('x', 'med', 'Medium state', 0.5, 1.0, l2='nobody measures it')],
         'edges': [_edge('lc', 'ac', 'arrow'), _edge('ld', 'ad', 'arrow'), _edge('x', 'ac', 'arrow'),
                   _edge('x', 'ad', 'arrow')],
         'result': 'no call joins c and d'},
        {'title': 'What FCI returns', 'sub': 'Proposition 4: arrowheads at both ends',
         'nodes': [_node('lc', 'comp', 'Load on c', *_LC), _node('ld', 'comp', 'Load on d', *_LD),
                   _node('ac', 'comp', 'Anomaly of c', *_AC), _node('ad', 'comp', 'Anomaly of d', *_AD),
                   _node('x', 'comp', 'Medium state', 0.5, 1.0, l2='absent from the data', off=True)],
         'edges': [_edge('lc', 'ac', 'arrow'), _edge('ld', 'ad', 'arrow'), _edge('ac', 'ad', 'both')],
         'result': 'a cause neither party is'},
        {'title': 'Three parties', 'sub': 'every pair marked the same way',
         'nodes': [_node('a', 'comp', 'Anomaly of c', 0.15, 0.1), _node('b', 'comp', 'Anomaly of d', 0.85, 0.1),
                   _node('c', 'comp', 'Anomaly of e', 0.5, 0.95)],
         'edges': [_edge('a', 'b', 'both'), _edge('b', 'c', 'both'), _edge('c', 'a', 'both')],
         'result': 'a group, never a name'},
    ],
    'aria': ('Three panels. First, the system of Definition 7: a measured load on component c points to the anomaly of '
             'c, a measured load on d points to the anomaly of d, and the medium state, which nobody measures, points '
             'to both anomalies. No arrow joins the two anomalies. Second, what FCI returns: the same loads point to '
             'the same anomalies, the medium state is crossed out as absent from the data, and the two anomalies are '
             'joined by one edge with an arrowhead at each end. Third, three parties: the '
             'anomalies of c, d and e, each pair joined by an edge with arrowheads at both ends.'),
    'caption': ('A medium nobody measures is a latent common cause of its parties\' anomalies. In the first panel the '
                'medium\'s state acts on two parties that never call each other, and a measured load acts on each '
                'party alone. FCI sees the loads and the anomalies and never the state. By Proposition 4 it keeps the '
                'two anomalies adjacent and puts an arrowhead at each end, its mark for a cause outside the data. '
                'With more parties, every pair carries the same mark, so the medium comes back as a group of '
                'components and never as a name.'),
}

LOOPS = {
    'nw': 0.4, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 320,
    'legend': [['comp', 'a converter, owned by one component'], ['med', 'the shared stock it feeds']],
    'panels': [
        {'title': 'A retry storm', 'sub': 'three converters, three owners, one loop',
         'nodes': [_node('t', 'comp', 'Timeout', 0.5, 0.0, l2='latency becomes error'),
                   _node('r', 'comp', 'Retry policy', 0.86, 0.85, l2='error becomes load'),
                   _node('q', 'med', 'Queue', 0.14, 0.85, l2='load becomes latency')],
         'edges': [_edge('q', 't', 'arrow', 'latency'), _edge('t', 'r', 'arrow', 'error'), _edge('r', 'q', 'arrow', 'load')],
         'result': 'its gain is the product of three gains'},
        {'title': 'Cloudflare, November 18, 2025', 'sub': 'errors became work on shared machines',
         'nodes': [_node('p', 'comp', 'Proxies', 0.5, 0.0, l2='uncaught errors'),
                   _node('e', 'comp', 'Error reporting', 0.86, 0.85, l2='adds debugging information'),
                   _node('c', 'med', 'CPU', 0.14, 0.85, l2='on the machines serving')],
         'edges': [_edge('p', 'e', 'arrow', 'errors'), _edge('e', 'c', 'arrow', 'work'), _edge('c', 'p', 'arrow', 'latency')],
         'result': 'the observers became parties of the medium'},
    ],
    'aria': ('Two panels, each a loop of three converters. First, a retry storm: a queue turns load into latency, a '
             'timeout turns latency into error, and a retry policy turns error into load, which flows back into the '
             'queue. Second, Cloudflare on November 18, 2025: the proxies send uncaught errors to error reporting, '
             'which adds debugging information and puts work on the CPU of the machines serving traffic, and that '
             'load feeds latency back into the proxies.'),
    'caption': ('A loop that crosses domains belongs to no component. In a retry storm each converter is correct where '
                'it sits, and each has an owner, while the gain around the loop is the product of three gains no one '
                'of them sees. Cloudflare\'s report records the same shape through its telemetry: the systems that '
                'enrich uncaught errors consumed large amounts of CPU, and the report traces the slower responses of '
                'the period to it. The '
                'Converter Loop Audit follows each converter\'s output until it comes back as an input and records '
                'the loop in the register.'),
}

def _feature(owner):
    nodes = [_node('ch', 'comp', 'ClickHouse cluster', 0.62, 0.0, l2='metadata'),
             _node('job', 'comp', 'Generation job', 0.62, 0.36, l2='every five minutes'),
             _node('f', 'med', 'Feature file', 0.62, 0.7, l2='about 60, then over 200 features', w=0.62),
             _node('px', 'comp', 'Every proxy', 0.62, 1.0, l2='preallocates 200')]
    edges = [_edge('ch', 'job', 'arrow'), _edge('job', 'f', 'arrow', 'writes'), _edge('f', 'px', 'arrow', 'loads')]
    if owner:
        nodes.append(_node('o', 'comp', 'Owner', 0.1, 1.0, l2='alert below 200'))
        edges.append(_edge('f', 'o', 'dash', 'gauge'))
    return nodes, edges


GAUGE = {
    'nw': 0.5, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 340,
    'legend': [['comp', 'a component, or the owner'], ['med', 'the feature file']],
    'panels': [
        {'title': 'Health checks', 'sub': 'each component reports on itself',
         'nodes': _feature(False)[0], 'edges': _feature(False)[1],
         'result': 'every check passes until the proxies load the file'},
        {'title': 'A gauge on the medium', 'sub': 'read where the file is written',
         'nodes': _feature(True)[0], 'edges': _feature(True)[1],
         'result': 'one reading covers every proxy'},
    ],
    'aria': ('Two panels with the same chain. A ClickHouse cluster supplies metadata to a generation job that runs '
             'every five minutes, the job writes the feature file, which went from about 60 to over 200 features, and '
             'every proxy loads the file into space preallocated for 200. First, health checks: each component '
             'reports on itself. Second, a gauge on the medium: an owner reads the file\'s feature count through a '
             'dashed gauge line and alerts below 200.'),
    'caption': ('Health checks see components, and the gauge sees the medium. Every component of Cloudflare\'s chain '
                'could report itself healthy while the feature file grew past what the proxies preallocate. A gauge '
                'on the file, its feature count against the 200 the proxies allow, reads the medium where it is '
                'written, before any proxy loads it, and one reading there covers the whole fleet.'),
}

def _queue(bound):
    return [_node('fe', 'comp', 'Query-frontends', 0.5, 0.0),
            _node('q', 'med', 'Query queue', 0.5, 0.5, l2='at %d per tenant: refuse with 429' % bound, w=0.7),
            _node('w', 'comp', 'Queriers', 0.5, 1.0, l2='16 workers')]


OVERFLOW = {
    'nw': 0.5, 'bp': 600, 'cols': 2, 'nmax': 380, 'ph': 300,
    'legend': [['comp', 'a component'], ['med', 'the queue, with its action at capacity']],
    'panels': [
        {'title': "Mimir's default bound", 'sub': "the scheduler's 100 outstanding per tenant",
         'nodes': _queue(100), 'edges': [_edge('fe', 'q', 'arrow', 'enqueue'), _edge('q', 'w', 'arrow', 'dequeue')],
         'result': 'median 1.418 s, 78.4 answered per second'},
        {'title': 'A bound the owner chose', 'sub': "the same refusal at the workers' count",
         'nodes': _queue(16), 'edges': [_edge('fe', 'q', 'arrow', 'enqueue'), _edge('q', 'w', 'arrow', 'dequeue')],
         'result': 'median 0.144 s, 72.2 answered per second'},
    ],
    'aria': ('Two panels with the same chain: query-frontends enqueue into the query queue, and 16 querier workers '
             'dequeue. First, Mimir\'s default bound: at 100 outstanding requests per tenant the queue refuses with '
             'status 429, and the run answered 78.4 queries per second at a median delay of 1.418 seconds. Second, a '
             'bound the owner chose: the same refusal at 16, the workers\' count, answered 72.2 per second at a '
             'median of 0.144 seconds.'),
    'caption': ('The bound decides what overload looks like. Both queues refuse a tenant\'s query with status 429 at '
                'their bound, and both numbers are decisions. At Mimir\'s default of 100 the queue holds work the '
                'workers cannot start, and the median delay was 1.418 seconds, against 0.144 seconds at the workers\' '
                'count of 16, which answered about six fewer queries per second. Means of five seeds on Tally\'s query '
                'path.'),
}

def _clients(label2):
    return [_node('c%d' % k, 'comp', 'Client copy %d' % k, x, 0.0, l2=label2) for k, x in ((1, 0.12), (2, 0.5), (3, 0.88))]


LEDGER = {
    'nw': 0.3, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 320,
    'legend': [['comp', 'a party, or the budget'], ['med', 'the shared medium']],
    'panels': [
        {'title': 'A budget per party', 'sub': 'gRPC: one token count per client channel',
         'nodes': _clients('a budget each') + [_node('s', 'med', 'Shared backend', 0.5, 0.95, l2='total: the sum of budgets', w=0.6)],
         'edges': [_edge('c1', 's', 'arrow', 'retries'), _edge('c2', 's', 'arrow'), _edge('c3', 's', 'arrow')],
         'result': 'nobody adds the budgets up'},
        {'title': 'One budget for the medium', 'sub': 'every copy draws on one count',
         'nodes': _clients('draws on it') + [_node('b', 'comp', 'Retry budget', 0.5, 0.5, l2='set by the owner', w=0.5),
                                            _node('s', 'med', 'Shared backend', 0.5, 0.95, w=0.6)],
         'edges': [_edge('c1', 'b', 'arrow'), _edge('c2', 'b', 'arrow'), _edge('c3', 'b', 'arrow'),
                   _edge('b', 's', 'arrow', 'retries within it')],
         'result': 'the owner sees the total and can change it'},
    ],
    'aria': ('Two panels. First, a budget per party: three client copies, each with a separate token count as gRPC keeps '
             'per client channel, send retries to a shared backend, whose total is the sum of the budgets. Second, '
             'one budget for the medium: the three copies draw on one retry budget set by the owner, and only '
             'retries within it reach the shared backend.'),
    'caption': ('A retry budget per party bounds each party, and the medium receives their sum. gRPC keeps its token '
                'count per client channel, so a backend behind many copies of many clients takes as many budgets as '
                'there are channels, and no one adds them up. The Gain Ledger moves the budget to the medium: one '
                'count that every party draws on, recorded in the register with an owner who can see the total.'),
}

def _frontends(label2):
    return [_node('f%d' % k, 'comp', 'Frontend copy %d' % k, x, 0.0, l2=label2) for k, x in ((1, 0.12), (2, 0.5), (3, 0.88))]


ARBITER = {
    'nw': 0.3, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 320,
    'legend': [['comp', 'a component'], ['med', 'the query queue']],
    'panels': [
        {'title': 'Copies on one signal', 'sub': "each limit reads the delay the other copies set",
         'nodes': _frontends('adaptive limit') + [_node('q', 'med', 'Query queue', 0.5, 0.62, l2='one delay, read by all', w=0.55),
                                                 _node('w', 'comp', 'Queriers', 0.5, 1.0)],
         'edges': [_edge('f1', 'q', 'both'), _edge('f2', 'q', 'both', 'reads delay, admits', t=0.22), _edge('f3', 'q', 'both'),
                   _edge('q', 'w', 'arrow')],
         'result': 'eight copies: median 0.682 s'},
        {'title': 'One control decides', 'sub': "the queue's owner caps the total",
         'nodes': _frontends('no adaptive limit') + [_node('q', 'med', 'Query queue', 0.5, 0.62, l2='capped at 16 by its owner', w=0.55),
                                                    _node('w', 'comp', 'Queriers', 0.5, 1.0)],
         'edges': [_edge('f1', 'q', 'arrow'), _edge('f2', 'q', 'arrow', 'enqueue', t=0.22), _edge('f3', 'q', 'arrow'),
                   _edge('q', 'w', 'arrow')],
         'result': 'median 0.144 s at every number of copies'},
    ],
    'aria': ('Two panels. First, copies on one signal: three frontend copies, each with an adaptive limit, read the '
             'query queue\'s delay and admit into it, shown as edges with arrowheads at both ends, and the queue feeds '
             'the queriers. With eight copies the median delay was 0.682 seconds. Second, one control decides: the '
             'copies have no adaptive limit and only enqueue, and the queue\'s owner caps it at 16, which gave a '
             'median of 0.144 seconds at every number of copies.'),
    'caption': ('Copies of one controller read one signal and act on it, so each reads what the others set. On the '
                'query queue each frontend copy\'s adaptive limit timed a delay the other copies kept up, and with '
                'eight copies the median delay was 0.682 seconds. Naming one control as the one that decides, here '
                'the queue owner\'s cap at the workers\' count, gave 0.144 seconds whatever the number of copies, and '
                'the Signal Arbiter records that choice in the register.'),
}

def _dist(label3, l23, cut):
    nodes = [_node('d1', 'comp', 'Distributor 1', 0.12, 0.0, l2='sees 2 of 3'),
             _node('d2', 'comp', 'Distributor 2', 0.5, 0.0, l2='sees 2 of 3'),
             _node('d3', 'comp', 'Distributor 3', 0.88, 0.0, l2=l23),
             _node('g', 'med', 'Gossip cluster', 0.5, 0.95, l2='split: dist3 cut off', w=0.5)]
    return nodes, [_edge('d1', 'g', 'both'), _edge('d2', 'g', 'both'), _edge('d3', 'g', 'dash', cut)]


ASSERTION = {
    'nw': 0.3, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 300,
    'legend': [['comp', 'a distributor and its view'], ['med', 'the medium the views come from']],
    'panels': [
        {'title': 'Views kept in code', 'sub': 'each divides the limit by the peers it sees',
         'nodes': _dist(None, 'sees only itself', 'cut off')[0], 'edges': _dist(None, 'sees only itself', 'cut off')[1],
         'result': '1.52 times the rate before the cut'},
        {'title': 'A declared condition', 'sub': 'a count below half the configured 3 is raised to 2',
         'nodes': _dist(None, 'sees 1, counts 2', 'cut off')[0], 'edges': _dist(None, 'sees 1, counts 2', 'cut off')[1],
         'result': '1.34, under its bound of 1.5'},
    ],
    'aria': ('Two panels. Three distributors share a rate limit through the gossip cluster, and distributor 3 is cut '
             'off from it, drawn as a dashed line. First, views kept in code: distributors 1 and 2 each see 2 of 3 '
             'peers and distributor 3 sees only itself, so it divides the limit by one, and the three admitted 1.52 '
             'times the rate before the cut. Second, a declared condition: a count below half of the 3 configured '
             'replicas is raised to 2, so distributor 3 sees 1 and counts 2, and the three admitted 1.34 times the '
             'rate, under a bound of 1.5.'),
    'caption': ('A view that lives in code cannot be questioned, and a declared one can. Each distributor divides the '
                'tenant\'s limit by the peers it sees, and the one cut off from gossip sees only itself and admits the '
                'whole limit. Declaring that a count below half the configured replicas is wrong, the bounded count of '
                'Proposition 6, turns that assumption into a checked condition. Ratios are to the rate admitted before '
                'the cut, means of five seeds.'),
}

def _products(throttled):
    names = [('g', 'Git', 0.1), ('a', 'API', 0.37), ('w', 'Webhooks', 0.63), ('x', 'Actions', 0.9)]
    out = []
    for i, label, x in names:
        off = (throttled is None) or (i == throttled)
        out.append(_node(i, 'comp', label, x, 0.0, off=off, **({'l2': 'held back'} if i == throttled else {})))
    return out


WEAKPOINT = {
    'nw': 0.24, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 300,
    'legend': [['comp', 'a product writing'], ['off', 'a product refused or held back'], ['med', 'the proxy\'s connections']],
    'panels': [
        {'title': 'Where it gave way', 'sub': "the proxy's limit, March 16, 2022",
         'nodes': _products(None) + [_node('p', 'med', 'Proxy connections', 0.5, 0.52, l2='at the maximum', w=0.5),
                                     _node('db', 'comp', 'mysql1', 0.5, 1.0)],
         'edges': [_edge(i, 'p', 'arrow') for i in 'gawx'] + [_edge('p', 'db', 'arrow')],
         'result': 'every product refused at once'},
        {'title': 'Where it was chosen', 'sub': 'webhooks throttled at peak, March 23, 2022',
         'nodes': _products('w') + [_node('p', 'med', 'Proxy connections', 0.5, 0.52, w=0.5),
                                    _node('db', 'comp', 'mysql1', 0.5, 1.0)],
         'edges': [_edge(i, 'p', 'arrow') for i in 'gax'] + [_edge('p', 'db', 'arrow')],
         'result': 'one product waits, the others keep writing'},
    ],
    'aria': ('Two panels. Four products, Git, API, Webhooks and Actions, write through the database proxy\'s '
             'connections to mysql1. First, where it gave way, March 16, 2022: the proxy is at its maximum and all '
             'four products are crossed out as refused. Second, where it was chosen, March 23, 2022: webhooks are '
             'crossed out as held back, and the other three keep writing through the proxy.'),
    'caption': ('A seam gives way where it is weakest unless someone chooses the place. GitHub\'s database proxy '
                'reached its maximum number of connections and refused writes for every product behind it. On March '
                '23 the team throttled webhooks at peak, a weak point chosen during the incident: one product\'s '
                'deliveries waited, and the others kept writing. Four of the products the report lists are drawn.'),
}


# Part 2: the eight genesis moves, each drawn as the incidence after the move, what it replaced crossed out.
def _move(title, sub, nodes, edges, result):
    return {'title': title, 'sub': sub, 'nodes': nodes, 'edges': edges, 'result': result}


GENESIS = {
    'nw': 0.4, 'bp': 600, 'cols': 2, 'nmax': 380, 'ph': 210,
    'legend': [['comp', 'a component, or a copy'], ['med', 'a medium'], ['off', 'what the move replaced']],
    'panels': [
        _move('Pooling', 'two stores become one', [
            _node('a', 'comp', 'Service A', 0.12, 0.0), _node('b', 'comp', 'Service B', 0.88, 0.0),
            _node('sa', 'med', 'Store of A', 0.12, 0.5, off=True), _node('sb', 'med', 'Store of B', 0.88, 0.5, off=True),
            _node('db', 'med', 'Shared database', 0.5, 1.0, w=0.5)],
            [_edge('a', 'db'), _edge('b', 'db')], 'more ends'),
        _move('Accretion', 'a party joins, one change at a time', [
            _node('p', 'comp', 'Producer', 0.12, 0.0), _node('c1', 'comp', 'Consumer', 0.5, 0.0),
            _node('c2', 'comp', 'New consumer', 0.88, 0.0), _node('t', 'med', 'Topic', 0.5, 1.0)],
            [_edge('p', 't', 'arrow'), _edge('t', 'c1', 'arrow'), _edge('t', 'c2', 'arrow')],
            'more ends, gradually'),
        _move('Indirection', 'a log replaces the push', [
            _node('d', 'comp', 'Distributor', 0.12, 0.0), _node('i', 'comp', 'Ingester', 0.88, 0.0),
            _node('push', 'comp', 'Push', 0.5, 0.0, off=True), _node('l', 'med', 'Log', 0.5, 1.0)],
            [_edge('d', 'l', 'arrow', 'writes'), _edge('l', 'i', 'arrow', 'consumes')],
            'an inside, and later more ends'),
        _move('Control', 'a loop reads a shared signal and acts', [
            _node('d', 'comp', 'Each distributor', 0.5, 0.0, w=0.5), _node('r', 'med', 'Ring', 0.12, 1.0),
            _node('t', 'med', 'Tenant traffic', 0.88, 1.0, w=0.44)],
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
            _node('a', 'comp', 'Service A', 0.12, 0.0), _node('b', 'comp', 'Service B', 0.5, 0.0, w=0.3),
            _node('up', 'comp', 'Upstream release', 0.84, 0.42, w=0.4),
            _node('c', 'med', 'Cache', 0.31, 1.0, l2='default size changed', w=0.56)],
            [_edge('a', 'c'), _edge('b', 'c'), _edge('up', 'c', 'dash', 'sets the default', t=0.3)],
            'a changed inside, no new end'),
    ],
    'aria': ('Eight panels, one per genesis move, each drawing the incidence after the move. Pooling: services A and B '
             'share one database, and their two stores are crossed out. Accretion: a producer and a consumer on a '
             'topic, joined by a new consumer. Indirection: a distributor writes a log that an ingester consumes, and '
             'the push between them is crossed out. Control: each distributor counts the members of a ring and admits '
             'its share of tenant traffic. Substrate: nodes of two regions both read one update schedule, an '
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
    'legend': [['comp', 'a component, or a setting'], ['med', 'the hour a query asks for'],
               ['off', 'a term no setting is copied to']],
    'panels': [
        {'title': 'One condition, three places', 'sub': 'every term must cover the cut-off',
         'nodes': [_node('q', 'comp', 'Queriers', 0.15, 0.0, l2='cut-off, lookback, copy'),
                   _node('i', 'comp', 'Ingesters', 0.85, 0.0, l2='retention, idle, deletion'),
                   _node('t', 'comp', 'Deployment tooling', 0.85, 1.0, l2='downscale delay', w=0.46),
                   _node('h', 'med', 'Recent samples', 0.3, 0.62, w=0.46),
                   _node('s', 'med', 'Store', 0.15, 1.0, l2='older than the cut-off')],
         'edges': [_edge('q', 'h', 'arrow', 'asks'), _edge('i', 'h', 'line', 'holds'), _edge('t', 'h', 'line', 'keeps'),
                   _edge('q', 's', 'arrow')],
         'result': 'no component checks one value against another'},
        {'title': 'What the configuration copies', 'sub': 'raising the lookback moves two terms',
         'nodes': [_node('l', 'comp', 'Lookback', 0.5, 0.0, l2='set by the operator'),
                   _node('dp', 'comp', 'Partition deletion', 0.15, 0.42, w=0.44),
                   _node('ds', 'comp', 'Downscale delay', 0.85, 0.42, w=0.44),
                   _node('ri', 'comp', 'Ingesters\' retention', 0.15, 1.0, off=True, w=0.44),
                   _node('ti', 'comp', 'Idle timeout', 0.5, 0.78, off=True, w=0.36),
                   _node('rq', 'comp', 'Queriers\' copy', 0.85, 1.0, off=True, w=0.44)],
         'edges': [_edge('l', 'dp', 'arrow', 'copied'), _edge('l', 'ds', 'arrow', 'copied')],
         'result': 'three terms stay at 13 hours'},
    ],
    'aria': ('Two panels. First, one condition in three places: the queriers, holding the store cut-off, the lookback '
             'and their copy of the retention, ask for the recent samples, which the ingesters hold under their '
             'retention, idle timeout and partition deletion delay, and which the deployment tooling keeps through '
             'its downscale delay. The queriers ask the store for anything older than the cut-off. Second, what the '
             'deployment configuration copies: the lookback is copied to the partition deletion delay and the '
             'downscale delay. The ingesters\' retention, the idle timeout and the queriers\' copy of the retention '
             'are crossed out, copied from nothing.'),
    'caption': ('One condition spans seven settings, and the configuration ties two of them to the lookback. The store '
                'cut-off must not exceed any of the six windows in which a source still holds the recent samples and '
                'the queriers still reach it. Mimir\'s deployment configuration copies the lookback into the partition '
                'deletion and downscale delays, and the other three terms keep their 13 hours whatever the lookback.'),
}


# Part 2: where a heavy read's cost lands, before and after the log.
def _decouple(log):
    nodes = [_node('d', 'comp', 'Distributors', 0.12, 0.0, l2='writers wait' if not log else 'acknowledged by the log',
                   w=0.46),
             _node('q', 'comp', 'Queriers', 0.88, 0.0, l2='heavy reads' if not log else 'strong reads', w=0.4),
             _node('i', 'comp', 'Ingesters', 0.5, 0.62),
             _node('c', 'med', 'Ingesters\' cores', 0.5, 1.0, w=0.5)]
    edges = [_edge('q', 'i', 'arrow', 'read' if not log else 'wait for the offset'), _edge('i', 'c')]
    if log:
        nodes.append(_node('l', 'med', 'Log', 0.12, 0.62, w=0.3))
        edges += [_edge('d', 'l', 'arrow', 'writes'), _edge('l', 'i', 'arrow', 'consume')]
    else:
        edges.append(_edge('d', 'i', 'arrow', 'push'))
    return nodes, edges


DECOUPLE = {
    'nw': 0.38, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 300,
    'legend': [['comp', 'a component'], ['med', 'a medium']],
    'panels': [
        {'title': 'Version 5: one path', 'sub': 'writes and reads share the cores',
         'nodes': _decouple(False)[0], 'edges': _decouple(False)[1],
         'result': 'heavy reads slow every write'},
        {'title': 'Version 6: a log between', 'sub': 'the push is gone from the drawing',
         'nodes': _decouple(True)[0], 'edges': _decouple(True)[1],
         'result': 'writes stay flat, strong reads wait'},
    ],
    'aria': ('Two panels. Version 5: distributors push to the ingesters and wait, queriers send heavy reads to the '
             'same ingesters, and both reach the ingesters\' cores. Version 6: distributors write to a log that '
             'acknowledges them, the ingesters consume the log, and queriers send strong reads that wait at the '
             'ingesters for the offset the log reported, on the same cores.'),
    'caption': ('Decoupling moves the shared medium, and the cost follows it. In version 5 a push waits on the '
                'ingesters, whose cores also serve heavy reads, so the reads slow every write. In version 6 the log '
                'acknowledges the push, and the reads that must see the latest writes wait for the ingesters to '
                'consume them on the same cores. The interface left the drawing, and the cores stayed shared.'),
}


# Part 2: the two fixes, and what each leaves.
FIXES2 = {
    'nw': 0.4, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 240,
    'legend': [['comp', 'a component, or its copies'], ['med', 'a medium'], ['off', 'absent from the test']],
    'panels': [
        {'title': 'Decouple with a queue', 'sub': 'the calls are gone',
         'nodes': [_node('p', 'comp', 'Producer', 0.15, 0.0), _node('c', 'comp', 'Consumer', 0.85, 0.0),
                   _node('qq', 'med', 'Queue', 0.5, 0.5, l2='stock, delay, order'),
                   _node('p2', 'comp', 'Later producer', 0.15, 1.0, w=0.44),
                   _node('c2', 'comp', 'Later consumer', 0.85, 1.0, w=0.44)],
         'edges': [_edge('p', 'qq', 'arrow'), _edge('qq', 'c', 'arrow'), _edge('p2', 'qq', 'arrow'),
                   _edge('qq', 'c2', 'arrow')],
         'result': 'its parties grow by accretion'},
        {'title': 'Test the new version alone', 'sub': 'what the test holds',
         'nodes': [_node('o', 'comp', 'Old copies', 0.15, 0.0, off=True), _node('n', 'comp', 'New copies', 0.85, 0.0),
                   _node('st', 'med', 'Empty store', 0.5, 1.0)],
         'edges': [_edge('n', 'st')],
         'result': 'no mixed configuration runs'},
        {'title': 'What the rollout runs', 'sub': 'the live set of the change',
         'nodes': [_node('o', 'comp', 'Old copies', 0.15, 0.0), _node('n', 'comp', 'New copies', 0.85, 0.0),
                   _node('st', 'med', 'Store', 0.5, 1.0, l2='data from the old version')],
         'edges': [_edge('o', 'st'), _edge('n', 'st')],
         'result': 'both versions meet in one store'},
    ],
    'aria': ('Three panels. First, decouple with a queue: a producer and a consumer joined through a queue with a '
             'stock, a delay and an order, which a later producer and a later consumer join too. Second, test the new '
             'version alone: new copies on an empty store, with the old copies crossed out as absent from the test. '
             'Third, what the rollout runs: old and new copies on one store holding data from the old version.'),
    'caption': ('Each fix is sound for what it targets and leaves a medium unchecked. A queue removes the calls and '
                'becomes a medium that later parties join with no further design decision. A test of the new version '
                'alone holds neither the old copies nor the data they left, and the rollout runs both, in one store.'),
}

# Part 3. Components keep the left column and media the right one in every panel; only what is drawn changes.
_SG_C = (('d', 'Distributor', 0.0), ('i', 'Ingester', 0.5), ('q', 'Querier', 1.0))


def _sg_components():
    return [_node(i, 'comp', label, 0.15, y) for i, label, y in _SG_C]


SERVICEGRAPH = {
    'nw': 0.42, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 280,
    'legend': [['comp', 'a component'], ['med', 'a medium'], ['off', 'a medium the graph does not draw']],
    'panels': [
        {'title': 'The register', 'sub': 'three media, seven parties',
         'nodes': _sg_components() + [_node('t', 'med', 'Kafka topic', 0.85, 0.0), _node('b', 'med', 'Blocks bucket', 0.85, 0.5),
                                      _node('o', 'med', 'Overrides file', 0.85, 1.0)],
         'edges': [_edge('d', 't'), _edge('i', 't'), _edge('i', 'b'), _edge('q', 'b'), _edge('d', 'o'), _edge('i', 'o'),
                   _edge('q', 'o')],
         'result': 'seven parties joined to media'},
        {'title': "Mimir's spans", 'sub': 'a service graph',
         'nodes': _sg_components() + [_node('t', 'med', 'Kafka topic', 0.85, 0.0, off=True),
                                      _node('b', 'med', 'Blocks bucket', 0.85, 0.5, off=True),
                                      _node('o', 'med', 'Overrides file', 0.85, 1.0, off=True)],
         'edges': [_edge('d', 'i', 'arrow'), _edge('q', 'i', 'arrow')],
         'result': 'no medium is a node'},
        {'title': 'eBPF instrumentation', 'sub': 'what the network shows',
         'nodes': _sg_components() + [_node('t', 'med', 'Kafka topic', 0.85, 0.0, l2='its brokers'),
                                      _node('b', 'med', 'Blocks bucket', 0.85, 0.5, l2='its endpoint'),
                                      _node('o', 'med', 'Overrides file', 0.85, 1.0, off=True)],
         'edges': [_edge('d', 't'), _edge('i', 't'), _edge('i', 'b'), _edge('q', 'b'), _edge('q', 'i', 'arrow')],
         'result': 'four of seven parties joined'},
    ],
    'aria': ('Three panels with the same three components, distributor, ingester and querier, in a column, and three '
             'media beside them. First, the register: the Kafka topic joined to the distributor and the ingester, the '
             'blocks bucket to the ingester and the querier, and the overrides file to all three. Second, a service '
             'graph from Mimir\'s spans: an arrow from the distributor to the ingester where the topic was, an arrow '
             'from the querier to the ingester for its calls, and all three media crossed out. Third, eBPF '
             'instrumentation: the topic, drawn as its brokers, joined to the distributor and the ingester, the '
             'bucket, drawn as its endpoint, joined to the ingester and the querier, the call arrow from the querier '
             'to the ingester, and the overrides file crossed out.'),
    'caption': ('A service graph keeps the components and their calls and drops the media between them. In the '
                'register these three media join seven parties. Mimir\'s spans draw the topic as an arrow from writer '
                'to reader and the bucket and the overrides not at all. eBPF instrumentation brings back the media '
                'behind network calls, the topic\'s brokers and the bucket\'s endpoint, and the overrides file, which '
                'every process rereads from a volume, stays absent.'),
}

_FX_C = (('r', 'Ruler', 0.0), ('q', 'Querier', 0.5), ('s', 'Store-gateway', 1.0))


def _fx_cache(l2):
    return _node('m', 'med', 'Metadata cache', 0.85, 0.5, l2=l2, off=True)


FIXES3 = {
    'nw': 0.42, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 280,
    'legend': [['comp', 'a component'], ['med', 'a medium'], ['off', 'a medium the fix does not reach']],
    'panels': [
        {'title': 'Trace more', 'sub': 'every call has a span',
         'nodes': [_node('q', 'comp', 'Querier', 0.15, 0.0), _node('i', 'comp', 'Ingester', 0.15, 1.0),
                   _node('o', 'med', 'Overrides file', 0.85, 0.5, l2='no call reaches it', off=True)],
         'edges': [_edge('q', 'i', 'arrow'), _edge('q', 'o', 'dash'), _edge('i', 'o', 'dash')],
         'result': 'the calls, and only the calls'},
        {'title': 'Kill components', 'sub': 'one experiment per component',
         'nodes': [_node('r', 'comp', 'Ruler', 0.15, 0.0, l2='partitioned'),
                   _node('q', 'comp', 'Querier', 0.15, 0.5, l2='node drained'),
                   _node('s', 'comp', 'Store-gateway', 0.15, 1.0, l2='pod terminated'),
                   _fx_cache('no experiment slows it')],
         'edges': [_edge(i, 'm', 'dash') for i, _, _ in _FX_C],
         'result': 'every component, never the medium'},
        {'title': 'Rank the services', 'sub': 'the candidates are components',
         'nodes': [_node('r', 'comp', 'Ruler', 0.15, 0.0, l2='ranked first'), _node('q', 'comp', 'Querier', 0.15, 0.5),
                   _node('s', 'comp', 'Store-gateway', 0.15, 1.0), _fx_cache('not a candidate')],
         'edges': [_edge(i, 'm', 'dash') for i, _, _ in _FX_C],
         'result': 'the best pick is a party'},
    ],
    'aria': ('Three panels. First, trace more: an arrow from the querier to the ingester for a traced call, and the '
             'overrides file, which no call reaches, crossed out with dashed lines to both. Second, kill components: '
             'the ruler partitioned, the querier\'s node drained and the store-gateway\'s pod terminated, each joined '
             'by a dashed line to the metadata cache, crossed out because no experiment slows it. Third, rank the '
             'services: the same three components, the ruler ranked first, and the metadata cache crossed out as no '
             'candidate.'),
    'caption': ('Each fix reaches the components and leaves the medium between them unseen. More tracing draws every '
                'call, and no call reaches a file every copy rereads. Chaos experiments fail one component at a time, '
                'and none of them slows the cache its parties share. A ranking of components picks one of the '
                'cache\'s parties, the ruler in every seed of Tally\'s cache fault, and the cache is never a '
                'candidate.'),
}

# Part 4: a control is a party of its medium. GitHub's cluster with its writers, then with the three controls.
def _cp_writers():
    return [_node(i, 'comp', label, x, 0.0) for i, label, x in
            (('g', 'Git', 0.1), ('a', 'API', 0.37), ('w', 'Webhooks', 0.63), ('x', 'Actions', 0.9))]


CONTROLPARTY = {
    'nw': 0.24, 'bp': 600, 'cols': 2, 'nmax': 400, 'ph': 300,
    'legend': [['comp', 'a party'], ['med', 'a medium']],
    'panels': [
        {'title': 'The writers', 'sub': 'who writes mysql1',
         'nodes': _cp_writers() + [_node('m', 'med', 'mysql1', 0.5, 0.75, w=0.5)],
         'edges': [_edge(i, 'm', 'arrow') for i in 'gawx'],
         'result': 'four parties that write'},
        {'title': 'With its controls', 'sub': 'who reads it and acts on it',
         'nodes': _cp_writers() + [_node('m', 'med', 'mysql1', 0.5, 0.5, w=0.5),
                                   _node('l', 'comp', 'Connection limit', 0.12, 1.0, l2='reads connections'),
                                   _node('f', 'comp', 'Failover', 0.5, 1.0, l2='reads health'),
                                   _node('t', 'comp', 'Webhook throttle', 0.88, 1.0, l2='reads load')],
         'edges': [_edge(i, 'm', 'arrow') for i in 'gawx'] + [_edge(i, 'm', 'both') for i in 'lft'],
         'result': 'seven parties, three of them controls'},
    ],
    'aria': ('Two panels. First, the writers: four products, Git, API, Webhooks and Actions, each with an arrow to '
             'the medium mysql1. Second, with its controls: the same four writers, and below the medium three '
             'controls joined to it by edges with arrowheads at both ends, the connection limit, which reads '
             'connections, the failover, which reads health, and the webhook throttle, which reads load.'),
    'caption': ('A control reads a medium and acts on it, so it is a party like the services that write. GitHub\'s '
                'cluster mysql1 had among its writers the four products drawn here, and three controls that each read '
                'its state and changed what every writer saw. The connection limit refused new connections, the '
                'failover moved every connection at once, and the webhook throttle held back one product. An edge with '
                'two heads is a control\'s sensing and its action.'),
}


# Part 4: three fixes that add a party, each drawn as the incidence after the fix.
FIXES4 = {
    'nw': 0.42, 'bp': 760, 'cols': 3, 'nmax': 380, 'ph': 280,
    'legend': [['comp', 'a party'], ['med', 'a medium']],
    'panels': [
        {'title': 'Pool the controllers', 'sub': 'one limit shared by the copies',
         'nodes': [_node('c', 'comp', 'Frontend copies', 0.15, 0.5, l2='eight, floor 3 each'),
                   _node('p', 'med', 'Pooled limit', 0.85, 0.0, l2='a new medium'),
                   _node('q', 'med', 'Query queue', 0.85, 1.0, l2='holds 24 at least')],
         'edges': [_edge('c', 'p', 'both'), _edge('c', 'q', 'arrow')],
         'result': 'a new medium, the floors in place'},
        {'title': 'Add another control', 'sub': 'a control on the control',
         'nodes': [_node('l', 'comp', 'Connection limit', 0.15, 0.0),
                   _node('f', 'comp', 'Failover', 0.15, 1.0, l2='added after an outage'),
                   _node('m', 'med', 'mysql1', 0.85, 0.5)],
         'edges': [_edge('l', 'm', 'both'), _edge('f', 'm', 'both')],
         'result': 'one more party, more loops'},
        {'title': "Hand it to the medium's team", 'sub': 'the team that runs the servers',
         'nodes': [_node('d', 'comp', 'Database team', 0.15, 0.0, l2='sees its servers'),
                   _node('p', 'comp', 'Products', 0.15, 1.0, l2='set their own load'),
                   _node('m', 'med', 'mysql1', 0.85, 0.5, l2='products unseen')],
         'edges': [_edge('d', 'm', 'both'), _edge('p', 'm', 'arrow')],
         'result': 'a title without the total'},
    ],
    'aria': ('Three panels. First, pool the controllers: the frontend copies, eight with a floor of three each, joined '
             'both ways to a pooled limit, a new medium, and with an arrow to the query queue, which holds at least '
             '24 requests. Second, add another control: the connection limit and a failover added after an outage, '
             'each joined both ways to mysql1. Third, hand it to the medium\'s team: the database team, which sees its '
             'servers, joined both ways to mysql1, and the products, which set their own load, with an arrow to it.'),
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
PART2 = {'controlparty', 'fixes4', 'servicegraph', 'fixes3', 'genesis', 'lookback_places', 'decouple', 'fixes2', 'migrations', 'latent', 'loops', 'gauge', 'overflow', 'ledger', 'arbiter', 'assertion', 'weakpoint'}


def block(name: str) -> str:
    """The post's HTML for one diagram: a canvas, the engine with the diagram's spec, and its caption."""
    d = DIAGRAMS[name]
    spec = {k: v for k, v in d.items() if k not in ('aria', 'caption')}
    head = ("(function(){\nvar cv=document.getElementById('diagram-%s');if(!cv)return;var ctx=cv.getContext('2d');"
            'var G=%s;\n' % (name, json.dumps(spec, separators=(',', ':'), ensure_ascii=False)))
    return ('<div style="margin:1.5em 0;">\n<canvas id="diagram-%s" role="img" aria-label="%s" '
            'style="width:100%%;display:block;"></canvas>\n<script>\n%s%s\n})();\n</script>\n'
            '<figcaption>%s</figcaption>\n</div>' % (name, d['aria'], head, ENGINE2 if name in PART2 else ENGINE, d['caption']))
