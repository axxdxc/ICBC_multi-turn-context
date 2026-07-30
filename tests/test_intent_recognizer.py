from pipeline.intent_recognizer import IntentRecognizer


def test_recognize_deposit():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("查询华为的存款情况")
    assert result.intent_code == "customer_insight.deposit"
    assert result.confidence > 0.6


def test_recognize_chat():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("今天几点下班")
    assert result.intent_code == "chat"


def test_recognize_unclear():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("那个东西怎么样了")
    assert result.intent_code == "unclear" or result.confidence < 0.6


def test_recognize_compare():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("对比华为和腾讯的存款")
    assert result.intent_code == "customer_insight.compare"
