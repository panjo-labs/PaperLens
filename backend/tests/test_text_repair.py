from app.providers.text_repair import repair_bare_entities


def test_repairs_symbol_that_lost_its_ampersand():
    # Real PubMed record 35441201 reads "0.76 plusmn; 1.4".
    assert repair_bare_entities("from 3.76 to 0.76 plusmn; 1.4 falls") == "from 3.76 to 0.76 ± 1.4 falls"


def test_leaves_ordinary_words_and_real_entities_alone():
    text = "the samples; ge and le are words; &plusmn; stays; plusmnx; untouched"
    assert repair_bare_entities(text) == text


def test_repairs_several_symbols():
    assert repair_bare_entities("p le; 0.05, 37 deg;C, beta; = 0.2") == "p ≤ 0.05, 37 °C, β = 0.2"
