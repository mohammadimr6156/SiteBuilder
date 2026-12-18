from app.services.sms_parser import parse_bank_sms, sender_is_allowed


def test_mellat_credit_rial():
    sms = "بانک ملت\nحساب 123456789\nواریز: 10,020 ریال\nمانده: 54,000,000 ریال\n1405/09/27"
    res = parse_bank_sms("BankMellat", sms, "rial")
    assert res.direction == "credit"
    assert res.amount_toman == 1002
    assert res.currency == "rial"
    assert "ملت" in res.bank


def test_blubank_persian_digits_and_toman():
    sms = "بلوبانک\nواریز پول\nمبلغ: ۱۰۰٬۰۲۵ تومان\nموجودی: ۵٬۰۰۰٬۰۰۰ تومان"
    res = parse_bank_sms("blu", sms, "rial")
    assert res.direction == "credit"
    assert res.amount_toman == 100025
    assert res.currency == "toman"
    assert "بلو" in res.bank


def test_blubank_rial_neshast():
    sms = "۲۵۰٬۰۳۰ ریال به حسابتان نشست.\nموجودی: ۱۲٬۵۰۰٬۰۰۰ ریال"
    res = parse_bank_sms("blu", sms, "rial")
    assert res.direction == "credit"
    assert res.amount_toman == 25003


def test_saderat_plus_sign_no_unit():
    sms = "بانک صادرات ایران\nحساب: 010555555\nواریز +1,500,040\nمانده 8,000,000\nسپهر"
    res = parse_bank_sms("BSI", sms, "rial")
    assert res.direction == "credit"
    assert res.amount_toman == 150004


def test_pasargad_bestankar_and_ghabel_bardasht():
    sms = "بانک پاسارگاد\nبستانکار: 2,500,070 ریال\nمانده قابل برداشت: 9,000,000 ریال"
    res = parse_bank_sms("BPI", sms, "rial")
    assert res.direction == "credit"
    assert res.amount_toman == 250007


def test_melli_card_to_card_deposit():
    sms = "بانک ملی ایران\nواریز به حساب 010123\nمبلغ: 3,890,120 ریال\nموجودی: 12,000,000 ریال"
    res = parse_bank_sms("BMI", sms, "rial")
    assert res.direction == "credit"
    assert res.amount_toman == 389012


def test_debit_ignored():
    for sms in [
        "بانک ملت\nبرداشت: 10,020 ریال\nمانده: 5,000,000 ریال",
        "خرید اینترنتی مبلغ 100,000 ریال",
        "از حساب بلو شما ۲۵۰٬۰۰۰ ریال برداشت شد.",
        "بانک سپه\n-500,000\nمانده: 1,000,000",
    ]:
        res = parse_bank_sms("Bank", sms, "rial")
        assert res.direction == "debit", f"Expected debit for: {sms}"


def test_otp_ignored():
    sms = "بانک سامان\nرمز پویا: 482910\nمبلغ: 1,002,000 ریال\nاین رمز را در اختیار دیگران قرار ندهید."
    res = parse_bank_sms("Saman", sms, "rial")
    assert res.direction == "unknown"


def test_sender_whitelist():
    assert sender_is_allowed("BankMellat", "")
    assert sender_is_allowed("BankMellat", "blu, BankMellat")
    assert sender_is_allowed("+9820004545", "9820004545")
    assert not sender_is_allowed("09120000000", "BankMellat, blu")
