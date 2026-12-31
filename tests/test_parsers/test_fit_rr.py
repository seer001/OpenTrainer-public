from opentrainer.parsers.fit_rr import _extract_rr


class _Field:
    def __init__(self, name, value):
        self.name = name
        self.value = value


class _Msg:
    def __init__(self, name, fields, dev_fields=None):
        self._name = name
        self.fields = fields
        self.dev_fields = dev_fields or []


class _FitFile:
    def __init__(self, messages):
        self._messages = messages

    def get_messages(self, name=None):
        return [m for m in self._messages if name is None or m._name == name]


def test_extract_from_standard_hrv_message():
    ff = _FitFile([
        _Msg("hrv", [_Field("time", [0.812, 0.799])]),
        _Msg("hrv", [_Field("time", [0.805])]),
    ])
    assert _extract_rr(ff) == [812.0, 799.0, 805.0]


def test_extract_from_developer_field_in_ms():
    ff = _FitFile([
        _Msg("record", [_Field("heart_rate", 150)],
             dev_fields=[_Field("RrInterval", [800, 790, 810])]),
    ])
    assert _extract_rr(ff) == [800.0, 790.0, 810.0]


def test_extract_ignores_implausible_values():
    ff = _FitFile([
        _Msg("record", [], dev_fields=[_Field("rr", [800, 99999, 790])]),
    ])
    assert _extract_rr(ff) == [800.0, 790.0]


def test_extract_returns_empty_when_no_rr():
    ff = _FitFile([_Msg("record", [_Field("heart_rate", 150)])])
    assert _extract_rr(ff) == []


def test_extract_hrv_drops_none_and_terminator():
    # fitparse can emit None or a 0.0 terminator inside an hrv.time list
    ff = _FitFile([_Msg("hrv", [_Field("time", [0.812, None, 0.0, 0.799])])])
    assert _extract_rr(ff) == [812.0, 799.0]
