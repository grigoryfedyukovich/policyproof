from copy import deepcopy
import pytest

from bench.b0plus_step3g_core_review import canonical_sha
from bench.b0plus_step3r_review_triage import consolidate


def source_row(mode, *, disposition='irrelevant_with_explanation'):
    source={'rule_id':'r-001','quote':'Do not use credit cards.'}
    row = {'item':'dev-fixture','mode':mode,'original_source_sha256':'sourceHash',
           'core_ids':['r-001'],'evidence_sha256':'proofHash'+mode,
           'obligations':[{'kind':'unsupported_fragment_relevance',
                           'obligation_id':'scope-'+mode,'source':source}]}
    report={'item':'dev-fixture','mode':mode,'step3j_evidence_sha256':row['evidence_sha256'],
            'source_completeness_certified':False,
            'source_applicability_certified':False,'release_certified':False,
            'entries':[{'obligation_id':'scope-'+mode,'kind':'unsupported_fragment_relevance',
                        'source_anchor_sha256':canonical_sha(source),
                        'disposition':disposition,'reason':'Only about different cards',
                        'required_repair':''}]}
    return row,report


def test_source_identical_two_modes_count_as_one_no_release():
    a, x=source_row('classical')
    b, y=source_row('normal-case')
    grouped=consolidate([a,b],[x,y])
    assert len(grouped)==1
    assert set(grouped[0]['modes'])=={'classical','normal-case'}
    assert grouped[0]['release_certified'] is False
    assert grouped[0]['materiality_formally_proved'] is False


def test_different_dispositions_fail_closed():
    a,x=source_row('classical')
    b,y=source_row('normal-case',disposition='potentially_material')
    with pytest.raises(ValueError, match='contradictory'):
        consolidate([a,b],[x,y])


def test_different_source_or_core_does_not_merge():
    a,x=source_row('classical')
    b,y=source_row('normal-case')
    b['core_ids']=['r-002']
    assert len(consolidate([a,b],[x,y]))==2


def test_tampered_evidence_hash_fail_closed():
    a,x=source_row('classical')
    x['step3j_evidence_sha256']='incorrect'
    with pytest.raises(ValueError,match='stale'):
        consolidate([a],[x])


def test_release_true_rejected():
    a,x=source_row('classical')
    x['release_certified']=True
    with pytest.raises(ValueError,match='release'):
        consolidate([a],[x])


def test_broken_obligation_anchor_rejected():
    a,x=source_row('classical')
    x['entries'][0]['source_anchor_sha256']='x'
    with pytest.raises(ValueError,match='binding'):
        consolidate([a],[x])


def test_duplicate_mode_rejected():
    a,x=source_row('classical')
    with pytest.raises(ValueError,match='duplicate'):
        consolidate([a,deepcopy(a)],[x,deepcopy(x)])


def test_missing_review_rejected():
    a,x=source_row('classical')
    with pytest.raises(ValueError,match='cohort'):
        consolidate([a],[])
