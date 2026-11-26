"""Use only the constant data already embedded in the official Windows x64 v1.0 release.

The file layout below applies exclusively to the checked SHA-256. No code from the
DOS executable is needed or reconstructed. The files produced are local build inputs.
"""
import argparse
from pathlib import Path
import hashlib
import re
import struct

ROOT = Path(__file__).resolve().parents[2]
DIGEST = "e144e4b074c664497e89dc7d93eca7f3f6a3aa1bc9a6f9920a5c34f30486b7e2"


def extract(exe):
    data = exe.read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Expected Steve Maughan's unmodified v1.0 Windows x64 release")
    pe = struct.unpack_from("<I",data,60)[0]
    opt = pe+24
    base = struct.unpack_from("<Q",data,opt+24)[0]
    section_table = opt+struct.unpack_from("<H",data,pe+20)[0]
    section_count = struct.unpack_from("<H",data,pe+6)[0]
    sections = [struct.unpack_from("<IIII",data,section_table+40*i+8) for i in range(section_count)]
    def slice_at(offset):
        va,length = struct.unpack_from("<QQ",data,offset)
        for _,rva,size,raw in sections:
            index = va-base-rva
            if 0<=index and index+length<=size:
                return data[raw+index:raw+index+length]
        raise ValueError("Invalid data slice in the release")
    def write(name,blob):
        path=ROOT/"reference"/name
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists() or path.read_bytes()!=blob:path.write_bytes(blob)
    # Full initialized board data and the two positional evaluation constant arrays.
    # The rook/king table index in evaltables.zig reads the latter segment at +0x29c.
    dg=data[0x171996a:0x172996a]
    assert dg[0x2ad4:0x2adc]==bytes([0,1,1,2,3,6,9,3]) and not any(dg[0x3200:])
    write("release/dgroup.bin",dg)
    write("release/far5857.bin",data[0x134b8af:0x134b8af+0xe60])
    write("release/far5846.bin",data[0x134b823:0x134b823+0x28])
    book=0x134ff70
    for i in range(17):
        blob=slice_at(book+i*16)
        if i<16:assert blob.startswith(b"M80K")
        write("original/M80/PRBOOK/"+(f"M80KEY.{i:03X}" if i<16 else "PRBOOK.M80"),blob)
    hashes=re.findall(r'"([0-9a-f]{64})"',(ROOT/"src/engine_data.zig").read_text())
    for i in range(6):
        name=slice_at(0x1342cd8+i*16).decode()
        blob=slice_at(0x1342cd8+(i+6)*16)
        assert re.fullmatch(r"K[PRQ]K\.TB[WB]",name) and hashlib.sha256(blob).hexdigest()==hashes[i]
        write("original/M80/TB/"+name,blob)
    for i in range(60):
        name=slice_at(0x12d9e28+i*16).decode()
        blob=slice_at(0x12d9e28+(i+60)*16)
        assert re.fullmatch(r"K[A-Z]{2,3}\.TB[WB]",name) and blob.startswith(bytes.fromhex("28b52ffd"))
        write("extracted/tablebases/"+name+".zst",blob)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("official_executable",type=Path)
    extract(parser.parse_args().official_executable)
