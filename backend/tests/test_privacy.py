from app.agents.privacy_agent import normalized_key, question_hash, redact


def test_email_and_phone_are_redacted():
    result = redact("Contact jane.doe@example.org or +44 20 7946 0958 about Veloxa")
    assert "[EMAIL]" in result.text and "[PHONE]" in result.text
    assert "jane.doe" not in result.text
    assert set(result.kinds) == {"email", "phone"}


def test_patient_identifiers_and_birth_dates_are_redacted():
    result = redact("Patient MRN-448213 date of birth 03/04/1961 takes Veloxa, is it safe?")
    assert "MRN-448213" not in result.text
    assert "03/04/1961" not in result.text
    assert "patient_id" in result.kinds and "date_of_birth" in result.kinds


def test_dosing_numbers_are_not_mistaken_for_phone_numbers():
    text = "The maximum daily dose of Veloxa is 20 mg, stored below 25 C, from 2026."
    result = redact(text)
    assert result.text == text
    assert result.changed is False


def test_eight_digit_number_is_below_the_phone_threshold():
    assert redact("batch 12345678 is unaffected").changed is False


def test_plain_name_after_the_word_patient_is_not_treated_as_an_identifier():
    assert redact("What does the leaflet say for a patient taking Pulmora?").changed is False


def test_normalized_key_ignores_case_order_and_punctuation():
    a = normalized_key("What is the maximum daily dose of Veloxa for adults?", "Veloxa")
    b = normalized_key("adults: VELOXA maximum daily dose, what is it", "Veloxa")
    assert a == b


def test_normalized_key_differs_by_product():
    assert normalized_key("storage of the tablets", "Veloxa") != normalized_key("storage of the tablets", "Pulmora")


def test_question_hash_is_sha256_hex():
    digest = question_hash("What is Veloxa?")
    assert len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
