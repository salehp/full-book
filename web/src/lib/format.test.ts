import { describe, expect, it } from 'vitest'
import { cost, date, dateTime, daysBetween, duration, longDate, money, moneyCompact, percent, plural, tidy } from './format'

describe('money', () => {
  it('drops cents at $1,000 and above and groups thousands', () => {
    expect(money(1000)).toBe('$1,000')
    expect(money(105000)).toBe('$105,000')
    expect(money(1234567.89)).toBe('$1,234,568')
    expect(money(999.999)).toBe('$1,000')
  })

  it('keeps cents below $1,000, when there are any', () => {
    expect(money(9.5)).toBe('$9.50')
    expect(money(999.99)).toBe('$999.99')
    expect(money(0.05)).toBe('$0.05')
    expect(money(850)).toBe('$850')
    expect(money(600)).toBe('$600')
    expect(money(0)).toBe('$0')
  })

  it('writes negative amounts with a true minus sign before the dollar sign', () => {
    expect(money(-34000)).toBe('−$34,000')
    expect(money(-12.3)).toBe('−$12.30')
  })

  it('says so when there is no amount', () => {
    expect(money(null)).toBe('not set')
    expect(money(undefined)).toBe('not set')
  })

  it('has a short form for chart axes', () => {
    expect(moneyCompact(850000)).toBe('$850k')
    expect(moneyCompact(1200000)).toBe('$1.2M')
    expect(moneyCompact(2000000)).toBe('$2M')
    expect(moneyCompact(0)).toBe('$0')
  })
})

describe('dates', () => {
  it('writes a calendar day as "20 Jan 2027"', () => {
    expect(date('2027-01-20')).toBe('20 Jan 2027')
    expect(date('2026-07-08')).toBe('8 Jul 2026')
    expect(date('2025-06-02')).toBe('2 Jun 2025')
  })

  it('does not move a calendar day with the time zone', () => {
    expect(date('2026-01-01')).toBe('1 Jan 2026')
    expect(date('2026-12-31')).toBe('31 Dec 2026')
  })

  it('writes the long form for the greeting', () => {
    expect(longDate('2026-12-15')).toBe('Tuesday 15 December 2026')
  })

  it('writes date and time in the reader’s own zone', () => {
    const local = new Date(2026, 11, 15, 2, 14, 7).toISOString()
    expect(dateTime(local)).toBe('15 Dec 2026, 02:14')
  })

  it('rewrites ISO dates inside text from the backend', () => {
    expect(tidy('Reviewed on 2025-06-02, 561 days ago.')).toBe('Reviewed on 2 Jun 2025, 561 days ago.')
    expect(tidy('No dates here: PRJ-2026 and $1,000.')).toBe('No dates here: PRJ-2026 and $1,000.')
  })

  it('rewrites long dates inside text from the backend', () => {
    expect(tidy('Monthly transfer to Larkspur Securities on July 11, 2026')).toBe('Monthly transfer to Larkspur Securities on 11 Jul 2026')
    expect(tidy('Sold on September 5, 2026 and matures 2027-01-20.')).toBe('Sold on 5 Sep 2026 and matures 20 Jan 2027.')
    expect(tidy('May 2026 is not a full date.')).toBe('May 2026 is not a full date.')
  })

  it('shows whole dollars in a sentence, as the amount columns do', () => {
    expect(tidy('$315,651.67 is sitting in checking and savings')).toBe('$315,652 is sitting in checking and savings')
    expect(tidy('Liquid cash is $315,651.67, against spending of $12,795.55 a month.')).toBe('Liquid cash is $315,652, against spending of $12,796 a month.')
    expect(tidy('Investing $30,000 would leave $2,859.50 in cash. The floor is $30,073.56.')).toBe('Investing $30,000 would leave $2,860 in cash. The floor is $30,074.')
    // Below $1,000 the cents stay, as money() keeps them. Whole amounts and other numbers are left alone.
    expect(tidy('A fee of $9.50 and a payment of $999.99.')).toBe('A fee of $9.50 and a payment of $999.99.')
    expect(tidy('$690,000 is sitting in checking. The goal is 85% likely. Cost $0.0123.')).toBe('$690,000 is sitting in checking. The goal is 85% likely. Cost $0.0123.')
    expect(tidy('$1000.00 on 2027-01-20')).toBe('$1,000 on 20 Jan 2027')
  })

  it('handles missing and unreadable values', () => {
    expect(date(null)).toBe('not set')
    expect(date('soon')).toBe('soon')
  })

  it('counts whole days between two calendar days', () => {
    expect(daysBetween('2026-12-15', '2027-01-20')).toBe(36)
    expect(daysBetween('2025-06-02', '2026-12-15')).toBe(561)
  })
})

describe('other figures', () => {
  it('formats percentages, durations and costs', () => {
    expect(percent(0.71)).toBe('71%')
    expect(percent(0.005, 2)).toBe('0.50%')
    expect(duration(420)).toBe('420 ms')
    expect(duration(1800)).toBe('1.8 s')
    expect(duration(192000)).toBe('3 min 12 s')
    expect(cost(0.0123)).toBe('$0.0123')
  })

  it('pluralises', () => {
    expect(plural(1, 'plan')).toBe('1 plan')
    expect(plural(12, 'plan')).toBe('12 plans')
  })
})
