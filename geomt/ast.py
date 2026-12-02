from __future__ import annotations
from dataclasses import dataclass
from typing import Any


@dataclass
class Ref:
    name: str
    span: Any

@dataclass
class Group:                      
    items: list
    span: Any


@dataclass
class NumLit:
    value: float
    deg: bool
    span: Any

@dataclass
class FuncCall:
    name: str
    args: list
    span: Any

@dataclass
class BinOp:
    op: str
    lhs: Any
    rhs: Any
    span: Any

@dataclass
class Neg:
    x: Any
    span: Any


@dataclass
class Inc:                        
    names: list
    span: Any
    extent: Any = None            

@dataclass
class Rel:                        
    op: str                       
    lhs: Any
    rhs: Any
    span: Any                     
    extent: Any = None            

@dataclass
class Call:                       
    receiver: Any                 
    method: str
    args: list
    span: Any
    recvs: Any = None             
    extent: Any = None            

@dataclass
class Not:
    x: Any
    span: Any

@dataclass
class And:
    items: list
    span: Any

@dataclass
class Or:
    items: list
    span: Any


@dataclass
class DeclItem:
    spec: Any                     
    names: list

@dataclass
class Decl:
    kind: str
    items: list
    span: Any
    extent: Any = None

@dataclass
class TupleItem:                  
    spec: Any                     
    groups: list                  

@dataclass
class TupleDecl:                  
    kinds: list
    items: list
    span: Any
    extent: Any = None

@dataclass
class Constraint:
    cond: Any
    span: Any
    extent: Any = None

@dataclass
class Param:
    kind: str
    name: str
    span: Any

@dataclass
class MethodDef:
    name: str
    params: list
    outs: list                    
    body: list
    span: Any

@dataclass
class ImportItem:
    names: Any                    
    module: Ref

@dataclass
class Import:
    items: list
    span: Any

@dataclass
class AssertDef:
    name: str
    params: Any
    hyps: list
    body: list
    span: Any

@dataclass
class Lit:
    lit: Any
    span: Any
