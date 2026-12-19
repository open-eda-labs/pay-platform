# /// script
# requires-python = ">=3.12"
# dependencies = ["grpcio==1.86.1", "grpcio-tools==1.86.1"]
# ///
"""Carga de reservas no LedgerService.Execute, com a janela do contrato: 32 comandos em voo.

uso: load.py <host:porta> <simples|stream> <comandos> <contas>
  simples: uma operação por chamada (abre o stream, 1 comando, 1 resposta, fecha), 32 chamadas.
  stream:  um stream só; o próximo comando sai quando volta uma resposta (proto/ledger/v1).
Imprime: segundos, op/s, p50, p95 e p99 em ms, erros gRPC e respostas fora de APPLIED.
O ghz não serve para o stream: manda sem esperar vaga, e o h2 do ledger derruba a conexão
(GOAWAY ENHANCE_YOUR_CALM "too_many_data_frames") com milhares de quadros parados no buffer.
"""

import asyncio
import random
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

import grpc
from grpc_tools import protoc

WINDOW = 32
PROTO = Path(__file__).resolve().parents[2] / "proto"

out = tempfile.mkdtemp()
args = [
    f"-I{PROTO}",
    f"--python_out={out}",
    f"--grpc_python_out={out}",
    "ledger/v1/ledger.proto",
]
if protoc.main(["protoc", *args]):
    sys.exit("protoc falhou")
sys.path.insert(0, out)
from ledger.v1 import ledger_pb2 as pb
from ledger.v1 import ledger_pb2_grpc

addr, mode, n, accounts = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
latencies, errors, not_applied = [], 0, 0


def command():
    p = str(uuid.uuid4())
    account = f"acc-bench-{random.randrange(accounts)}"
    return pb.ExecuteRequest(
        command_id=f"{p}:reserve",
        payment_id=p,
        reserve=pb.Reserve(account_id=account, amount_cents=1),
    )


def record(outcome, started):
    global not_applied
    latencies.append(time.perf_counter() - started)
    not_applied += outcome != pb.OUTCOME_APPLIED


async def simple(stub, todo):
    global errors
    while todo:
        todo.pop()
        started = time.perf_counter()
        call = stub.Execute()
        try:
            await call.write(command())
            await call.done_writing()
            record((await call.read()).outcome, started)
        except grpc.aio.AioRpcError:
            errors += 1  # sem retentativa: carga de medição, o erro só conta


async def stream(stub):
    global errors
    window, sent = asyncio.Semaphore(WINDOW), {}

    async def requests():
        for _ in range(n):
            await window.acquire()
            req = command()
            sent[req.command_id] = time.perf_counter()
            yield req

    try:
        async for resp in stub.Execute(requests()):
            record(resp.outcome, sent.pop(resp.command_id))
            window.release()
    except grpc.aio.AioRpcError:
        errors += 1
    errors += len(sent)  # enviados sem resposta


async def main():
    async with grpc.aio.insecure_channel(addr) as channel:
        stub = ledger_pb2_grpc.LedgerServiceStub(channel)
        started = time.perf_counter()
        if mode == "simples":
            todo = list(range(n))
            await asyncio.gather(*(simple(stub, todo) for _ in range(WINDOW)))
        else:
            await stream(stub)
        elapsed = time.perf_counter() - started
    q = statistics.quantiles(latencies, n=100)
    print(
        f"{elapsed:.2f} {len(latencies) / elapsed:.0f} {q[49] * 1e3:.1f} {q[94] * 1e3:.1f} {q[98] * 1e3:.1f} {errors} {not_applied}"
    )


asyncio.run(main())
