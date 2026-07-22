import datetime
import io

import numpy as np

from voyager_flyby.io.pvl import parse_pvl, parse_pvl_datetime, parse_pvl_value
from voyager_flyby.io.vicar import decode_vicar


def test_pvl_datetime_parsing():
    # Test standard ISO string
    dt1 = parse_pvl_datetime("1980-11-12T18:30:22.000Z")
    assert dt1 == datetime.datetime(1980, 11, 12, 18, 30, 22, tzinfo=datetime.timezone.utc)

    # Test DOY string
    dt2 = parse_pvl_datetime("1980-317T18:30:22.000")
    # Day 317 of 1980 is Nov 12 (since 1980 is a leap year!)
    # Let's verify:
    # Jan 31, Feb 29 (leap year), Mar 31, Apr 30, May 31, Jun 30, Jul 31, Aug 31, Sep 30, Oct 31, Nov 12
    # 31+29+31+30+31+30+31+31+30+31+12 = 317! Yes!
    assert dt2 == datetime.datetime(1980, 11, 12, 18, 30, 22, tzinfo=datetime.timezone.utc)

    # Test UNK placeholder in datetime parser
    assert parse_pvl_datetime("UNK") is None


def test_pvl_value_parsing():
    assert parse_pvl_value("123") == 123
    assert parse_pvl_value("-123.45") == -123.45
    assert parse_pvl_value('"HELLO"') == "HELLO"
    assert parse_pvl_value("'WORLD'") == "WORLD"
    assert parse_pvl_value("15.0 <SEC>") == 15.0
    assert parse_pvl_value("NULL") is None
    assert parse_pvl_value("UNK") is None
    assert parse_pvl_value("unk") is None
    assert parse_pvl_value("'UNK'") is None
    assert parse_pvl_value('"UNK"') is None

    # List parsing
    assert parse_pvl_value("(123, 456)") == [123, 456]


def test_pvl_parser():
    pvl_text = """
    /* This is a comment block */
    PRODUCT_ID = "C1636936_GEOMED";
    IMAGE_TIME = 1980-11-12T18:30:22.000Z;

    OBJECT = IMAGE_STRUCTURE
      LINE_SAMPLES = 1000;
    END_OBJECT = IMAGE_STRUCTURE;

    END;
    """

    res = parse_pvl(pvl_text)
    assert res["PRODUCT_ID"] == "C1636936_GEOMED"
    assert isinstance(res["IMAGE_TIME"], datetime.datetime)
    assert res["IMAGE_STRUCTURE"]["LINE_SAMPLES"] == 1000


def test_vicar_decoder():
    # Construct a valid dummy VICAR label + image bytes
    # NL=1000, NS=1000, NBB=0, FORMAT='BYTE'
    label_text = "LBLSIZE=200 FORMAT='BYTE' NL=1000 NS=1000 NBB=0 "
    label_bytes = label_text.ljust(200).encode("ascii")
    assert len(label_bytes) == 200

    # Create 1000 * 1000 image bytes with value 50
    pixels = np.ones(1000 * 1000, dtype=np.uint8) * 50
    vicar_file_content = label_bytes + pixels.tobytes()

    stream = io.BytesIO(vicar_file_content)
    image = decode_vicar(stream)

    assert image.shape == (1000, 1000)
    assert image.dtype == np.float32
    assert np.all(image == 50.0)


def test_vicar_decoder_with_nbb():
    # Construct a dummy VICAR with NBB (line prefix) bytes
    # NL=1000, NS=1000, NBB=4, FORMAT='BYTE'
    label_text = "LBLSIZE=200 FORMAT='BYTE' NL=1000 NS=1000 NBB=4 "
    label_bytes = label_text.ljust(200).encode("ascii")

    # Construct data line-by-line: 4 prefix bytes + 1000 pixel bytes
    lines_list = []
    for i in range(1000):
        prefix = b"\x00\x00\x00\x00"
        line_pixels = np.ones(1000, dtype=np.uint8) * 100
        lines_list.append(prefix + line_pixels.tobytes())

    vicar_file_content = label_bytes + b"".join(lines_list)

    stream = io.BytesIO(vicar_file_content)
    image = decode_vicar(stream)

    assert image.shape == (1000, 1000)
    assert np.all(image == 100.0)
