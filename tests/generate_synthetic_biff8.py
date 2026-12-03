"""Write a minimal BIFF8 Workbook stream inside a version-3 OLE compound file.

All labels, metadata, energies and intensities are generated below. The single
regular FAT sector suffices for this fixed-size fixture (no mini streams).
"""
import math
import struct
from pathlib import Path


def record(opcode, data=b""):
    return struct.pack("<HH", opcode, len(data)) + data


def bof(kind):
    return record(0x0809, struct.pack("<4H2I", 0x0600, kind, 0x0DBB, 0x07CC, 0x41, 6))


def worksheet(rows):
    stream = bytearray(bof(0x0010))
    for row, values in enumerate(rows):
        for col, value in enumerate(values):
            cell = struct.pack("<HHH", row, col, 0)
            if isinstance(value, str):
                data = value.encode("utf-16le")
                stream += record(0x0204, cell + struct.pack("<HB", len(data)//2, 1) + data)
            elif value is not None:
                stream += record(0x0203, cell + struct.pack("<d", value))
    return bytes(stream) + record(0x000A)


def workbook_stream():
    sheets = {}
    for name, high in (("Te3d Scan", 590), ("Sb3d Scan", 544), ("C1s Scan", 289),
                       ("Bi4f Scan", 166), ("XPS Survey", 1000)):
        rows = [["Axis", "Energy"], ["Source Gun Type", "Al K Alpha"],
                ["Number of Scans", "10"], ["Energy Step Size", "0.100 eV"]]
        rows.extend([[] for _ in range(14-len(rows))])
        rows.extend([["Binding Energy (E)", None, "Backgnd.", None, "Envelope", "AV component A"],
                     ["eV", None, "counts/s", "counts/s", "counts/s", "counts/s"]])
        for i in range(91):
            peak = round(800 * math.exp(-((i-42)/8)**2))
            rows.append([high-i/10, None, "0\x00" if i == 0 else 200, 200+peak, 200+peak, peak])
        sheets[name] = worksheet(rows)
    for name in ("Peak Table", "Titles", "Notes"):
        sheets[name] = worksheet([["Not a spectrum"], [1, 2], [2, 4], [3, 9]])

    def boundsheet(offset, name):
        return record(0x0085, struct.pack("<IBBBB", offset, 0, 0, len(name), 0) + name.encode("ascii"))

    globals_start = bof(0x0005) + record(0x0042, struct.pack("<H", 1200))
    end = record(0x000A)
    offset = len(globals_start + end) + sum(len(boundsheet(0,n)) for n in sheets)
    directory = bytearray()
    for name, sheet in sheets.items():
        directory.extend(boundsheet(offset, name))
        offset += len(sheet)
    return globals_start + directory + end + b"".join(sheets.values())


def generate(path):
    stream = workbook_stream()
    sector = 512
    count = math.ceil(len(stream)/sector)
    free, end, fat = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD
    assert 4096 <= len(stream) and count + 2 <= 128
    # Workbook sectors 0..count-1, directory sector count, FAT sector count+1.
    header = bytearray(sector)
    header[:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    struct.pack_into("<5H", header, 24, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<9I", header, 40, 0, 1, count, 0, 4096, end, 0, end, 0)
    struct.pack_into("<109I", header, 76, count+1, *([free]*108))

    def entry(name, kind, child, start, length):
        data = bytearray(128)
        title = (name + "\0").encode("utf-16le")
        data[:len(title)] = title
        struct.pack_into("<HBBIII", data, 64, len(title), kind, 1, free, free, child)
        struct.pack_into("<IQ", data, 116, start, length)
        return data

    directory = entry("Root Entry", 5, 1, end, 0) + entry("Workbook", 2, free, 0, len(stream))
    chain = [*range(1,count), end, end, fat]
    chain += [free] * (128-len(chain))
    path = Path(path)
    path.write_bytes(header + stream.ljust(count*sector, b"\0") +
                     directory.ljust(sector, b"\0") + struct.pack("<128I", *chain))
    return path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output)
