import pytest

from bibi_reviews.complaint_stats import period_context, complaint_counts


def test_followup_complaint_uses_active_purchases_in_its_own_period():
    reviews = [
        {'purchase_id': 'old', 'created_at': '2026-06-01'},
        {'purchase_id': 'old', 'created_at': '2026-08-01'},
        {'purchase_id': 'new', 'created_at': '2026-08-02'},
    ]
    context = period_context(reviews)
    rows = [{'voice': 'old', 'month': '2026-08'}, {'voice': 'new', 'month': '2026-08'},
            {'voice': 'old', 'month': '2026-08'}]
    result = complaint_counts(rows, context)
    assert context['recent_voices'] == {'old', 'new'}
    assert result['recent_voices'] == 2
    assert result['per_100_voices_recent'] == 100


def test_purchase_can_be_counted_once_in_each_period_without_independent_test():
    context = period_context([
        {'purchase_id': 'a', 'created_at': '2026-05-01'},
        {'purchase_id': 'a', 'created_at': '2026-08-01'},
        {'purchase_id': 'b', 'created_at': '2026-08-01'},
    ])
    result = complaint_counts([{'voice': 'a', 'month': '2026-05'},
                               {'voice': 'a', 'month': '2026-08'}], context)
    assert result['voices'] == 1
    assert result['earlier_voices'] == result['recent_voices'] == 1
    assert result['per_100_voices_earlier'] == 100
    assert result['per_100_voices_recent'] == 50
    assert result['change_pp'] == -50
    assert result['p_rising'] is None
    assert result['test_status'] == 'overlapping_purchases'


def test_recent_window_contains_calendar_months_without_reviews():
    context = period_context([{'purchase_id': 'a', 'created_at': '2025-12-01'},
                              {'purchase_id': 'b', 'created_at': '2026-04-13'}])
    assert context['recent_months'] == ['2026-02', '2026-03', '2026-04']
    assert context['months'] == ['2025-12', '2026-01', '2026-02', '2026-03', '2026-04']
    assert context['voices_by_month']['2026-03'] == set()


def test_missing_comparison_does_not_report_zero_prevalence_or_significance():
    context = period_context([{'purchase_id': 'a', 'created_at': '2026-10-01'}])
    result = complaint_counts([{'voice': 'a', 'month': '2026-10'}], context)
    assert result['per_100_voices_earlier'] is None
    assert result['change_pp'] is None
    assert result['p_rising'] is None
    assert result['test_status'] == 'insufficient_periods'
    assert period_context([])['months'] == []


def test_disjoint_nonempty_periods_use_exact_comparison():
    reviews = [{'purchase_id': f'old{i}', 'created_at': '2026-01-01'} for i in range(10)]
    reviews += [{'purchase_id': f'new{i}', 'created_at': '2026-10-01'} for i in range(10)]
    rows = [{'voice': f'new{i}', 'month': '2026-10'} for i in range(10)]
    result = complaint_counts(rows, period_context(reviews))
    assert result['p_rising'] == pytest.approx(1 / 184756)
    assert result['test_status'] == 'fisher_exact'


def test_complaint_outside_denominator_is_rejected():
    context = period_context([{'purchase_id': 'a', 'created_at': '2026-10-01'}])
    with pytest.raises(ValueError, match='purchase'):
        complaint_counts([{'voice': 'missing', 'month': '2026-10'}], context)
