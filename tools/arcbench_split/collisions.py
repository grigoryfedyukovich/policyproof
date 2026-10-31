import ast, sys
sys.path.insert(0,'.')
from analysis import analyze
from collections import defaultdict

def bound_anywhere(node):
    s=set()
    for n in ast.walk(node):
        if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del)): s.add(n.id)
        elif isinstance(n,ast.arg): s.add(n.arg)
        elif isinstance(n,(ast.FunctionDef,ast.ClassDef,ast.AsyncFunctionDef)): s.add(n.name)
        elif isinstance(n,ast.alias): s.add((n.asname or n.name).split('.')[0])
        elif isinstance(n,ast.ExceptHandler) and n.name: s.add(n.name)
        elif isinstance(n,(ast.MatchAs,ast.MatchStar)) and getattr(n,'name',None): s.add(n.name)
    return s

def collisions(units, owner, modnames=None):
    modnames = modnames or {u.module for u in units}
    bad=defaultdict(list)
    topnames=set(owner)
    for u in units:
        used={owner[r.name] for r in u.refs if r.name in owner and owner[r.name]!=u.module}
        b=bound_anywhere(u.node)
        for m in used:
            if m in b: bad[m].append((u.names[0],'local-binding'))
    for m in modnames:
        if m in topnames: bad[m].append(('<toplevel>','is a top-level name'))
    return bad

if __name__=="__main__":
    src,lines,tree,units,imported,owner=analyze()
    bad=collisions(units,owner)
    for m,v in sorted(bad.items()):
        print(f"{m}: {len(v)} collisions, e.g. {v[:4]}")
    print("modules with collisions:",sorted(bad))
