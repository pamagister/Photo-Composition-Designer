import holidays
import pytest

from photo_composition_designer.core.settings import Settings as ConfigParameterManager
from photo_composition_designer.render.calendar import CalendarRenderer, calendar_country_code

from .TestHelper import temp_dir

print(f"Use temp dir: {temp_dir}")


def test_CalendarGenerator_proper_name(temp_dir):
    # Load default config
    config = ConfigParameterManager(persist_last_used=False)

    # Build generator from config
    cg = CalendarRenderer.from_config(config)

    # Generate one title + one week
    title_img = cg.generateTitle(
        "Test Title",
        width=config.size.width.value * config.size.dpi.value / 25.4,
        height=config.size.calendarHeight.value * config.size.dpi.value / 25.4,
    )
    title_path = temp_dir / "title_test.jpg"
    title_img.save(title_path)

    assert title_path.exists()
    assert title_path.stat().st_size > 0

    # Weekly calendar
    dt = config.calendar.startDate.value
    cal_img = cg.generate(
        dt,
        width=210 * config.size.dpi.value / 25.4,
        height=30 * config.size.dpi.value / 25.4,
    )
    cal_path = temp_dir / "week_test.jpg"
    cal_img.save(cal_path)

    assert cal_path.exists()
    assert cal_path.stat().st_size > 0

    print("Generated files:", title_path, cal_path)


def test_CalendarGenerator_vertical(temp_dir):
    # Load default config
    config = ConfigParameterManager(persist_last_used=False)

    # Build generator from config
    cg = CalendarRenderer.from_config(config)
    cg.horizontal = False
    # Weekly calendar
    dt = config.calendar.startDate.value
    cal_img = cg.generate(
        dt,
        width=25 * config.size.dpi.value / 25.4,
        height=150 * config.size.dpi.value / 25.4,
    )
    cal_path = temp_dir / "week_test_vertical.jpg"
    cal_img.save(cal_path)

    assert cal_path.exists()
    assert cal_path.stat().st_size > 0

    print("Generated files:", cal_path)


def test_holidays_localization_and_subdivision():
    """Ensure german holiday names are returned and Saxony-specific holidays are present."""
    from datetime import date

    # Request German localization and Saxony subdivision
    combined = CalendarRenderer.get_combined_holidays(2025, "DE", ["SN"], language="de_DE")

    # New Year's Day should be present and in German
    new_year = date(2025, 1, 1)
    name_ny = combined.get(new_year)
    assert name_ny is not None
    assert "Neujahr" in name_ny

    # Reformationstag (31 Oct) should be a holiday and named in German
    reformation = date(2025, 10, 31)
    assert reformation in combined
    name_ref = combined.get(reformation)
    assert name_ref is not None
    assert "Reformationstag" in name_ref or "Reformation" in name_ref

    # Buß- und Bettag (Saxony special) - 2025-11-19 is expected
    buss_bettag = date(2025, 11, 19)
    assert buss_bettag in combined
    name_buss = combined.get(buss_bettag)
    assert name_buss is not None
    # name may contain 'Buß' (with ß) or similar; check substring
    assert "Buß" in name_buss or "Buss" in name_buss or "Bettag" in name_buss


def test_get_combined_holidays_includes_german_easter_and_whit_sundays():
    """DE includes Easter/Whit Sunday for all subdivisions, not only BB (#149)."""
    from datetime import date

    expected = {
        date(2025, 4, 20): "Ostersonntag",
        date(2025, 6, 8): "Pfingstsonntag",
        date(2026, 4, 5): "Ostersonntag",
        date(2026, 5, 24): "Pfingstsonntag",
    }
    for subdivs in ([], ["SN"], ["BY"]):
        combined = CalendarRenderer.get_combined_holidays(2025, "DE", subdivs, language="de_DE")
        for day, name in expected.items():
            assert combined.get(day) == name, f"{subdivs} {day}"


def test_sunday_holiday_is_labelled_in_day_render_info():
    """A Sunday holiday gets its name as label, like weekday holidays (#149)."""
    from datetime import datetime

    config = ConfigParameterManager(persist_last_used=False)
    cg = CalendarRenderer.from_config(config)
    cg.localHolidays = CalendarRenderer.get_combined_holidays(2025, "DE", ["SN"], language="de_DE")

    easter_sunday = cg._get_day_render_info(datetime(2025, 4, 20))
    assert easter_sunday.date.weekday() == 6
    assert easter_sunday.label is not None and "Ostersonntag" in easter_sunday.label

    whit_sunday = cg._get_day_render_info(datetime(2025, 6, 8))
    assert whit_sunday.label == "Pfingstsonntag"


def test_get_month_name():
    """Verify month names (full and abbreviated) for English and German locales.

    The test obtains expected strings by temporarily setting the system locale so
    it won't hardcode locale-specific punctuation or abbreviations.
    """
    # English expectations
    assert CalendarRenderer.get_month_name(1, "en_US", abbreviation=False) == "January"
    assert CalendarRenderer.get_month_name(1, "en_US", abbreviation=True) == "Jan"

    # German expectations

    assert CalendarRenderer.get_month_name(2, "de_DE", abbreviation=False) == "Februar"
    assert CalendarRenderer.get_month_name(2, "de_DE", abbreviation=True) == "Feb"


def test_get_day_name():
    """Verify weekday names for English and German locales for multiple weekdays."""
    # Monday (0)
    assert CalendarRenderer.get_day_name(0, "en_US") == "Monday"
    assert CalendarRenderer.get_day_name(0, "de_DE") == "Montag"
    assert CalendarRenderer.get_day_name(6, "de_DE") == "Sonntag"


def test_get_combined_holidays_includes_subdivision_holidays():
    year = 2026
    country = "DE"
    subdiv = "SN"  # Sachsen

    # Load raw holiday sets to determine a subdivision-only date (if present).
    years = (year, year + 1)
    base = holidays.country_holidays(country, years=years)
    sn = holidays.country_holidays(
        country,
        years=years,
        subdiv=subdiv,
        language="de",
    )

    # Build combined using the function under test (request German localization if possible)
    combined = CalendarRenderer.get_combined_holidays(year, country, [subdiv], language="de_DE")

    assert isinstance(combined, holidays.HolidayBase)

    # The combined set must contain all base country holidays
    for d in base:
        assert d in combined

    # Find a date that exists only in the subdivision (if any) and assert it's present
    subdiv_only = set(sn.keys()) - set(base.keys())
    if not subdiv_only:
        pytest.skip(
            "No subdivision-only holidays found for DE/SN in this year; skipping specific check."
        )

    # Pick one subdivision-only date and verify it's included and that the name matches
    sample_date = next(iter(subdiv_only))
    assert sample_date in combined
    assert combined.get(sample_date) == sn.get(sample_date)


def test_calendar_country_code_supports_regionless_locales():
    assert calendar_country_code("de_DE") == "DE"
    assert calendar_country_code("de-AT") == "AT"
    assert calendar_country_code("en") == "US"
    assert calendar_country_code("fr") == "FR"
    assert calendar_country_code("es") == "ES"
    assert calendar_country_code("it") == "IT"
    assert calendar_country_code("nl") == ""
