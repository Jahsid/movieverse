import ctypes as c
import errno
import os
from pathlib import Path
import socket
import sys
sys.path.insert(0,str(Path.cwd()))

lib=c.CDLL('libseccomp.so.2')
lib.seccomp_init.argtypes=[c.c_uint32]
lib.seccomp_init.restype=c.c_void_p
lib.seccomp_syscall_resolve_name.argtypes=[c.c_char_p]
lib.seccomp_rule_add.argtypes=[c.c_void_p,c.c_uint32,c.c_int,c.c_uint]
lib.seccomp_load.argtypes=[c.c_void_p]
lib.seccomp_release.argtypes=[c.c_void_p]
ctx=lib.seccomp_init(0x7fff0000)
assert ctx
for syscall in (b'socket',b'connect',b'io_uring_setup'):
    n=lib.seccomp_syscall_resolve_name(syscall)
    assert n>=0 and lib.seccomp_rule_add(ctx,0x00050000|errno.EPERM,n,0)==0
assert lib.seccomp_load(ctx)==0
lib.seccomp_release(ctx)
for family in (socket.AF_INET,socket.AF_INET6,socket.AF_UNIX):
    try:
        socket.socket(family)
    except PermissionError as error:
        assert error.errno==errno.EPERM
    else:
        raise RuntimeError('socket unexpectedly allowed')
a,b=socket.socketpair()
with a,b:
    a.settimeout(2)
    b.settimeout(2)
    a.sendall(b'wake')
    assert b.recv(4)==b'wake'
    libc=c.CDLL(None,use_errno=True)
    assert libc.connect(a.fileno(),None,0)==-1 and c.get_errno()==errno.EPERM

import psycopg
def blocked(*args,**kwargs):
    raise RuntimeError('PostgreSQL connection blocked')
psycopg.connect=blocked
psycopg.Connection.connect=blocked
psycopg.AsyncConnection.connect=blocked
for connect in (psycopg.connect,psycopg.Connection.connect,psycopg.AsyncConnection.connect):
    try:
        connect()
    except RuntimeError as error:
        assert str(error)=='PostgreSQL connection blocked'
    else:
        raise RuntimeError('driver guard missing')
assert os.environ.get('MOVIEVERSE_RUN_POSTGRES_INTEGRATION')=='0'
assert 'MOVIEVERSE_TEST_DATABASE_URL' not in os.environ
assert os.environ['DATABASE_URL']=='sqlite://'
print('GUARDS local socketpair passed; socket creation/native connect and psycopg entry points blocked',flush=True)

if sys.argv[1]=='smoke':
    from contextlib import asynccontextmanager
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    state=[]
    @asynccontextmanager
    async def lifespan(app):
        state.append('start')
        yield
        state.append('stop')
    app=FastAPI(lifespan=lifespan)
    @app.get('/')
    def probe():
        return {'probe': 'ok'}
    with TestClient(app) as client:
        r=client.get('/')
        assert r.status_code==200 and r.json()=={'probe':'ok'}
    assert state==['start','stop']
    print('SMOKE lifespan and response passed',flush=True)
else:
    import pytest
    raise SystemExit(pytest.main(sys.argv[1:]))
