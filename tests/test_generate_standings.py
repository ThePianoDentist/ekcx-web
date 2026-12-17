"""
Pytest tests for generate_standings_2025.py script.
"""
import pytest
from pathlib import Path
import sys
import pandas as pd

# Add scripts directory to path
sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

from generate_standings_2025 import (
    calculate_points,
    normalize_name,
    are_names_similar,
    levenshtein_distance,
    find_similar_riders,
    determine_category_from_filename,
    resolve_canonical_name,
    choose_rider_target,
    choose_team_target,
    normalize_rider_and_team_names,
    read_race_result,
)


class TestCalculatePoints:
    """Tests for the calculate_points function."""
    
    def test_top_positions(self):
        """Test that top positions return correct points."""
        assert calculate_points(1) == 100
        assert calculate_points(2) == 94
        assert calculate_points(3) == 90
        assert calculate_points(4) == 86
        assert calculate_points(5) == 83
        assert calculate_points(6) == 80
        assert calculate_points(7) == 78
        assert calculate_points(8) == 76
        assert calculate_points(9) == 74
        assert calculate_points(10) == 72
        assert calculate_points(11) == 70
        assert calculate_points(12) == 69
    
    def test_beyond_top_12(self):
        """Test that positions beyond 12 decrease by 1 point each."""
        assert calculate_points(13) == 68  # 69 - 1
        assert calculate_points(14) == 67  # 69 - 2
        assert calculate_points(20) == 61  # 69 - 8
        assert calculate_points(69) == 12  # 69 - 57
    
    def test_very_low_positions(self):
        """Test that very low positions don't go negative."""
        assert calculate_points(100) >= 0
        assert calculate_points(200) >= 0
    
    def test_zero_or_negative_position(self):
        """Test handling of invalid positions."""
        assert calculate_points(0) == 0
        assert calculate_points(-1) == 0


class TestNormalizeName:
    """Tests for the normalize_name function."""
    
    def test_basic_normalization(self):
        """Test basic name normalization."""
        assert normalize_name("John") == "JOHN"
        assert normalize_name("  Mary  ") == "MARY"
        assert normalize_name("John  Paul") == "JOHN PAUL"
    
    def test_empty_strings(self):
        """Test handling of empty strings."""
        assert normalize_name("") == ""
        assert normalize_name("   ") == ""
    
    def test_nan_values(self):
        """Test handling of NaN values."""
        assert normalize_name(pd.NA) == ""
        assert normalize_name(float('nan')) == ""


class TestLevenshteinDistance:
    """Tests for the levenshtein_distance function."""
    
    def test_identical_strings(self):
        """Test that identical strings have distance 0."""
        assert levenshtein_distance("hello", "hello") == 0
        assert levenshtein_distance("", "") == 0
    
    def test_single_character_difference(self):
        """Test single character differences."""
        assert levenshtein_distance("cat", "bat") == 1
        assert levenshtein_distance("cat", "cats") == 1
        assert levenshtein_distance("cat", "at") == 1
    
    def test_multiple_differences(self):
        """Test multiple character differences."""
        assert levenshtein_distance("kitten", "sitting") == 3
        assert levenshtein_distance("hello", "world") == 4
    
    def test_empty_strings(self):
        """Test with empty strings."""
        assert levenshtein_distance("", "hello") == 5
        assert levenshtein_distance("hello", "") == 5


class TestAreNamesSimilar:
    """Tests for the are_names_similar function."""
    
    def test_exact_matches(self):
        """Test that exact matches are similar."""
        assert are_names_similar("John", "John") is True
        assert are_names_similar("Michael", "MICHAEL") is True
    
    def test_known_variations(self):
        """Test known name variations."""
        assert are_names_similar("Michael", "Mike") is True
        assert are_names_similar("Mike", "Michael") is True
        assert are_names_similar("James", "Jim") is True
        assert are_names_similar("Christopher", "Chris") is True
        assert are_names_similar("Matthew", "Matt") is True
    
    def test_single_character_typos(self):
        """Test single character typos for longer names."""
        assert are_names_similar("Michael", "MICHAEL") is True  # Case difference (exact match after upper)
        # Note: The function requires same length for typo matching
        # Same length typos should match (both > 4 chars and same length)
        assert are_names_similar("Mathew", "Matthew") is False  # Different lengths, won't match as typo
        assert are_names_similar("Richar", "Richad") is True  # Same length (6 chars), 1 char difference
        assert are_names_similar("Michal", "Michael") is False  # Different lengths
    
    def test_short_names_no_typo_matching(self):
        """Test that short names don't match on typos."""
        # PENYS vs DENYS are both 5 chars, which is > 4, so they might match
        # But they're very different (P vs D), so the function should handle this
        # Names <= 4 chars shouldn't match on typos
        assert are_names_similar("PEN", "DEN", allow_typos=True) is False
        assert are_names_similar("ABC", "XYZ", allow_typos=True) is False
    
    def test_empty_or_none(self):
        """Test handling of empty/None names."""
        assert are_names_similar("", "John") is False
        assert are_names_similar("John", "") is False
        assert are_names_similar(None, "John") is False


class TestFindSimilarRiders:
    """Tests for the find_similar_riders function."""
    
    def test_exact_match_surname_different_forename_variation(self):
        """Test matching when surname matches and forename is a variation."""
        riders = [
            ("SMITH", "Michael"),
            ("SMITH", "Mike"),
        ]
        similar = find_similar_riders(riders)
        assert len(similar) == 1
        assert (("SMITH", "Michael"), ("SMITH", "Mike")) in similar or \
               (("SMITH", "Mike"), ("SMITH", "Michael")) in similar
    
    def test_exact_match_forename_different_surname_typo(self):
        """Test matching when forename matches and surname has a typo."""
        riders = [
            ("MALIK", "Omar"),
            ("MALEK", "Omar"),
        ]
        similar = find_similar_riders(riders)
        assert len(similar) == 1
    
    def test_no_match_different_people(self):
        """Test that different people don't match."""
        riders = [
            ("SMITH", "John"),
            ("JONES", "Mary"),
        ]
        similar = find_similar_riders(riders)
        assert len(similar) == 0
    
    def test_both_names_variations(self):
        """Test matching when both names are variations."""
        riders = [
            ("SMITH", "Michael"),
            ("SMITH", "Mike"),
        ]
        similar = find_similar_riders(riders)
        assert len(similar) >= 1
    
    def test_case_insensitive_matching(self):
        """Test that matching is case insensitive."""
        riders = [
            ("Smith", "John"),
            ("SMITH", "JOHN"),
        ]
        # These should match exactly first, so won't appear in similar riders
        # But the function should handle them
        similar = find_similar_riders(riders)
        # Exact matches are filtered out in find_similar_riders
        assert len(similar) == 0  # Because they match exactly (case insensitive)

    def test_same_surname_short_forename_prefix(self):
        """Anna vs Ana on the same surname (below global 4-char typo threshold)."""
        riders = [
            ("MASON", "Anna"),
            ("MASON", "Ana"),
        ]
        similar = find_similar_riders(riders)
        assert len(similar) == 1

    def test_same_surname_different_short_forenames_no_match(self):
        """Do not merge arbitrary 3-letter forenames on the same surname."""
        riders = [
            ("SMITH", "Tom"),
            ("SMITH", "Tim"),
        ]
        assert find_similar_riders(riders) == []


class TestDetermineCategoryFromFilename:
    """Tests for the determine_category_from_filename function."""
    
    def test_elite_female(self):
        """Test detection of elite female category."""
        assert determine_category_from_filename("Elite Female-r4-.xlsx") == "womens"
        assert determine_category_from_filename("Elite Women-r4-.xlsx") == "womens"
        assert determine_category_from_filename("EKCX 2025 Elite Female-r4-.xlsx") == "womens"
        assert determine_category_from_filename("EKCX 2026 Duke of York R2 Womens-r5-.xlsx") == "womens"
        assert determine_category_from_filename("EKCX 2026 Farthingloe R3 Women-r5-.xlsx") == "womens"
    
    def test_elite_open(self):
        """Test detection of elite open category."""
        assert determine_category_from_filename("Elite Open-r5-.xlsx") == "mens"
        assert determine_category_from_filename("Senior Open-r5-.xlsx") == "mens"
        assert determine_category_from_filename("EKCX 2025 Elite Open-r5-.xlsx") == "mens"
    
    def test_under_12(self):
        """Test detection of under 12 category."""
        assert determine_category_from_filename("Under 12-r1-.xlsx") == "u12"
        assert determine_category_from_filename("U12-r1-.xlsx") == "u12"
        assert determine_category_from_filename("EKCX 2025 Under 12-r1-.xlsx") == "u12"
        assert (
            determine_category_from_filename(
                "2026-12-13-EKCX 2026 Lydden R4 Under12-r1-.xlsx"
            )
            == "u12"
        )
    
    def test_under_16(self):
        """Test detection of under 16 category."""
        assert determine_category_from_filename("Under 16-r2-.xlsx") == "youth"
        assert determine_category_from_filename("U16-r2-.xlsx") == "youth"
        assert determine_category_from_filename("EKCX 2025 Under 16-r2-.xlsx") == "youth"
        assert (
            determine_category_from_filename(
                "2026-12-13-EKCX 2026 Lydden R4 Youth-r3-.xlsx"
            )
            == "youth"
        )
    
    def test_v40(self):
        """Test detection of V40 category."""
        assert determine_category_from_filename("V40 Open-r3-.xlsx") == "v40"
        assert determine_category_from_filename("M40 Open-r3-.xlsx") == "v40"
        assert determine_category_from_filename("EKCX 2025 V40 Open-r3-.xlsx") == "v40"
    
    def test_v50(self):
        """Test detection of V50 category."""
        assert determine_category_from_filename("V50 Open-r6-.xlsx") == "v50"
        assert determine_category_from_filename("M50 Open-r6-.xlsx") == "v50"
        assert determine_category_from_filename("EKCX 2025 V50 Open-r6-.xlsx") == "v50"
        assert determine_category_from_filename("EKCX 2026 Sandwich R1 Masters 50-r6-.xlsx") == "v50"

    def test_masters_40(self):
        """2026 exports use Masters 40 rather than V40."""
        assert determine_category_from_filename("EKCX 2026 Sandwich R1 Masters 40-r4-.xlsx") == "v40"

    def test_combined_farthingloe_races(self):
        """Round 3 exports several age groups in one file; they still score on one table."""
        assert determine_category_from_filename(
            "EKCX 2026 Farthingloe R3 Junior, Senior, M40-49 Open.xlsx"
        ) == "v40"
        assert determine_category_from_filename(
            "EKCX 2026 Farthingloe R3 M50, M60, M70 Open.xlsx"
        ) == "v50"
        assert determine_category_from_filename(
            "EKCX 2026 Farthingloe R3 Under 16, Under 14.xlsx"
        ) == "youth"

    def test_try_cx_does_not_score(self):
        """Try CX is a participation race and is left out of the standings."""
        assert determine_category_from_filename("EKCX 2026 Sandwich R1 Try CX-r2-.xlsx") == "skip"

    def test_unknown_category(self):
        """Test that unknown categories return 'unknown'."""
        assert determine_category_from_filename("Unknown Category.xlsx") == "unknown"
        assert determine_category_from_filename("random.xlsx") == "unknown"


class TestBlankChipRows:
    """A placed row with no name is shown on the event page but does not score."""

    def test_blank_eighth_does_not_promote_seventh_to_eighth_points(self, tmp_path):
        # Setup:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        for _ in range(4):
            ws.append(["meta"] * 3)
        ws.append(["Pos", "Bib", "Last Name", "First Name", "Team", "Category", "Gender"])
        ws.append([7, 1, "WALDEN-SMITH", "Hannah", "SFA", "Senior", "Women"])
        ws.append([8, 2, None, None, None, None, None])
        path = tmp_path / "chip.xlsx"
        wb.save(path)

        # Run:
        df = read_race_result(path)

        # Check:
        assert len(df) == 1
        assert int(df.iloc[0]["Pos"]) == 7
        assert calculate_points(int(df.iloc[0]["Pos"])) == 78


class TestIntegration:
    """Integration tests for the standings generation."""
    
    def test_points_calculation_sequence(self):
        """Test that points decrease correctly."""
        points = [calculate_points(i) for i in range(1, 21)]
        # Should decrease monotonically (except for specific values)
        assert points[0] > points[1]  # 100 > 94
        assert points[1] > points[2]  # 94 > 90
        assert points[11] > points[12]  # 70 > 69
        assert points[12] > points[13]  # 69 > 68
    
    def test_name_normalization_and_similarity(self):
        """Test that normalized names can be matched."""
        name1 = normalize_name("Michael Smith")
        name2 = normalize_name("Mike  Smith")
        # After normalization, "Michael" and "Mike" should be similar
        assert are_names_similar("Michael", "Mike") is True


class TestResolveCanonicalName:
    """Tests for the resolve_canonical_name function."""
    
    def test_no_normalization(self):
        """Test that name without normalization returns itself."""
        normalizations = {}
        assert resolve_canonical_name("John", normalizations) == "John"
        assert resolve_canonical_name(("SMITH", "John"), normalizations) == ("SMITH", "John")
    
    def test_single_normalization(self):
        """Test resolving through a single normalization."""
        normalizations = {"Mike": "Michael"}
        assert resolve_canonical_name("Mike", normalizations) == "Michael"
    
    def test_chain_normalization(self):
        """Test resolving through a chain of normalizations."""
        normalizations = {
            "Mike": "Michael",
            "Michael": "MICHAEL"
        }
        # Should resolve to the final canonical name
        result = resolve_canonical_name("Mike", normalizations)
        assert result == "MICHAEL"
    
    def test_circular_reference_detection(self):
        """Test that circular references are detected and don't cause infinite loops."""
        normalizations = {
            "Mike": "Michael",
            "Michael": "Mike"  # Circular reference
        }
        # Should break the cycle and return one of the names (not loop forever)
        result = resolve_canonical_name("Mike", normalizations)
        assert result in ["Mike", "Michael"]  # Should return one of them, not loop
    
    def test_rider_tuple_normalization(self):
        """Test resolving rider tuples through normalization chain."""
        normalizations = {
            ("SMITH", "Mike"): ("SMITH", "Michael"),
            ("SMITH", "Michael"): ("SMITH", "MICHAEL")
        }
        result = resolve_canonical_name(("SMITH", "Mike"), normalizations)
        assert result == ("SMITH", "MICHAEL")


class TestChooseRiderTarget:
    """Tests for the choose_rider_target function."""
    
    def test_frequency_preference(self):
        """Test that more frequent name is chosen."""
        counts = {("SMITH", "John"): 5, ("SMITH", "Jon"): 2}
        target = choose_rider_target(("SMITH", "John"), ("SMITH", "Jon"), counts)
        assert target == ("SMITH", "John")
    
    def test_length_preference_when_frequency_equal(self):
        """Test that longer name is chosen when frequency is equal."""
        counts = {("SMITH", "John"): 3, ("SMITH", "Jonathan"): 3}
        target = choose_rider_target(("SMITH", "John"), ("SMITH", "Jonathan"), counts)
        assert target == ("SMITH", "Jonathan")  # Longer first name
    
    def test_alphabetical_preference_when_equal(self):
        """Test that alphabetical order is used when frequency and length are equal."""
        counts = {("SMITH", "John"): 3, ("JONES", "John"): 3}
        target = choose_rider_target(("SMITH", "John"), ("JONES", "John"), counts)
        # SMITH > JONES alphabetically
        assert target == ("SMITH", "John")
    
    def test_no_counts(self):
        """Test behavior when counts are not provided."""
        counts = {}
        target = choose_rider_target(("SMITH", "John"), ("SMITH", "Jonathan"), counts)
        assert target == ("SMITH", "Jonathan")  # Longer name wins


class TestChooseTeamTarget:
    """Tests for the choose_team_target function."""
    
    def test_frequency_preference(self):
        """Test that more frequent team name is chosen."""
        counts = {"Team A": 5, "Team B": 2}
        target = choose_team_target("Team A", "Team B", counts)
        assert target == "Team A"
    
    def test_length_preference_when_frequency_equal(self):
        """Test that longer team name is chosen when frequency is equal."""
        counts = {"Team": 3, "Team Cycling Club": 3}
        target = choose_team_target("Team", "Team Cycling Club", counts)
        assert target == "Team Cycling Club"
    
    def test_alphabetical_preference_when_equal(self):
        """Test that alphabetical order is used when frequency and length are equal."""
        counts = {"Team A": 3, "Team B": 3}
        target = choose_team_target("Team A", "Team B", counts)
        assert target == "Team B"  # "Team B" > "Team A" alphabetically


class TestNormalizeRiderAndTeamNames:
    """Tests for the normalize_rider_and_team_names function."""
    
    def test_team_case_insensitive_exact_match(self):
        """Case-only team spellings collapse to one canonical form."""
        all_results = {
            "mens": {
                "1": [
                    {"last_name": "A", "first_name": "Ann", "team": "VCL", "position": 1, "points": 100}
                ],
                "2": [
                    {"last_name": "B", "first_name": "Bob", "team": "vcl", "position": 2, "points": 94}
                ],
                "3": [
                    {"last_name": "C", "first_name": "C", "team": "Vcl", "position": 3, "points": 90}
                ],
            }
        }
        _, team_norms = normalize_rider_and_team_names(
            all_results, merge_similar=False, use_script_predefined=False
        )
        assert all_results["mens"]["1"][0]["team"] == all_results["mens"]["2"][0]["team"]
        assert all_results["mens"]["2"][0]["team"] == all_results["mens"]["3"][0]["team"]
        assert len({k.upper(): v for k, v in team_norms.items()}) <= 2

    def test_exact_match_case_insensitive(self):
        """Test that case-insensitive exact matches are normalized."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Team A', 'position': 1, 'points': 100}
                ],
                '2': [
                    {'last_name': 'Smith', 'first_name': 'john', 'team': 'Team A', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # Should normalize case variations to one canonical form
        # Check that results are normalized
        assert all_results['mens']['1'][0]['last_name'] == all_results['mens']['2'][0]['last_name']
        assert all_results['mens']['1'][0]['first_name'] == all_results['mens']['2'][0]['first_name']
    
    def test_similar_rider_names(self):
        """Test that similar rider names are normalized."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'Michael', 'team': 'Team A', 'position': 1, 'points': 100}
                ],
                '2': [
                    {'last_name': 'SMITH', 'first_name': 'Mike', 'team': 'Team A', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # Should normalize Mike -> Michael (or vice versa based on frequency)
        # Check that both results have the same normalized name
        norm1 = (all_results['mens']['1'][0]['last_name'], all_results['mens']['1'][0]['first_name'])
        norm2 = (all_results['mens']['2'][0]['last_name'], all_results['mens']['2'][0]['first_name'])
        assert norm1 == norm2
    
    def test_similar_team_names(self):
        """Test that similar team names are normalized."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Kingston Wheelers', 'position': 1, 'points': 100}
                ],
                '2': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Kingston Wheelers CC', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # Should normalize similar team names
        # The more frequent or longer name should be chosen
        team1 = all_results['mens']['1'][0]['team']
        team2 = all_results['mens']['2'][0]['team']
        # They should be normalized to the same name
        assert team1 == team2
    
    def test_predefined_team_normalizations(self):
        """Test that predefined team normalizations are applied."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'LEC', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # LEC should be normalized to Limited Edition Cycling
        assert all_results['mens']['1'][0]['team'] == 'Limited Edition Cycling'
        assert 'LEC' in team_norms
        assert team_norms['LEC'] == 'Limited Edition Cycling'

    def test_vcl_is_vc_londres(self):
        """VCL is the short name for VC Londres."""
        all_results = {
            'youth': {
                '1': [
                    {'last_name': 'HAINES', 'first_name': 'George', 'team': 'VCL', 'position': 2, 'points': 94},
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'VC Londres', 'position': 8, 'points': 76},
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)

        assert all_results['youth']['1'][0]['team'] == 'VC Londres'
        assert all_results['youth']['1'][1]['team'] == 'VC Londres'
        assert team_norms['VCL'] == 'VC Londres'

    def test_licence_backed_rider_nicknames(self):
        """Ollie/Jo/Ben are the same riders as the longer forms on a shared licence."""
        # Setup:
        all_results = {
            'youth': {
                '1': [{'last_name': 'BRADFORD', 'first_name': 'Ollie', 'team': '4T+ Cyclopark', 'position': 4, 'points': 86}],
                '2': [{'last_name': 'BRADFORD', 'first_name': 'Oliver', 'team': '4T+ Cyclopark', 'position': 1, 'points': 100}],
            },
            'womens': {
                '1': [{'last_name': 'MALPASS', 'first_name': 'Joanne', 'team': 'VC Deal', 'position': 4, 'points': 86}],
                '2': [{'last_name': 'MALPASS', 'first_name': 'Jo', 'team': 'VC Deal', 'position': 3, 'points': 90}],
            },
            'v40': {
                '1': [{'last_name': 'SPURRIER', 'first_name': 'Benedict', 'team': 'ViCiOUS VELO', 'position': 30, 'points': 51}],
                '2': [{'last_name': 'SPURRIER', 'first_name': 'Ben', 'team': 'ViCiOUS VELO', 'position': 36, 'points': 45}],
            },
        }
        # Run:
        normalize_rider_and_team_names(all_results)
        # Check:
        assert all_results['youth']['1'][0]['first_name'] == 'Oliver'
        assert all_results['youth']['2'][0]['first_name'] == 'Oliver'
        assert all_results['womens']['1'][0]['first_name'] == 'Joanne'
        assert all_results['womens']['2'][0]['first_name'] == 'Joanne'
        assert all_results['v40']['1'][0]['first_name'] == 'Benedict'
        assert all_results['v40']['2'][0]['first_name'] == 'Benedict'

    def test_round_3_name_spellings(self):
        """Farthingloe typos stay on the rider who already has a licence."""
        # Setup:
        all_results = {
            'v50': {
                '1': [{'last_name': 'BURT', 'first_name': 'Randolph', 'team': 'VC Deal', 'position': 29, 'points': 52}],
                '3': [{'last_name': 'BURT', 'first_name': 'Randolpoh', 'team': 'VC Deal', 'position': 28, 'points': 53}],
            },
            'womens': {
                '2': [{'last_name': 'CALEIA-RAMOS', 'first_name': 'Natasha', 'team': 'ASSOS UK Racing Team', 'position': 6, 'points': 80}],
                '3': [{'last_name': 'CALDAR-RAMOS', 'first_name': 'Natasha', 'team': 'ASSOS Race Team', 'position': 5, 'points': 83}],
            },
        }
        # Run:
        normalize_rider_and_team_names(all_results)
        # Check:
        assert all_results['v50']['3'][0]['first_name'] == 'Randolph'
        assert all_results['womens']['2'][0]['last_name'] == 'CALDAR-RAMOS'
        assert all_results['womens']['3'][0]['last_name'] == 'CALDAR-RAMOS'

    def test_adam_de_wilde_spellings(self):
        """Adam's surname is spelled three ways across the 2026 rounds."""
        # Setup:
        all_results = {
            'v40': {
                '2': [{'last_name': 'DEWILDE-GREY', 'first_name': 'Adam', 'team': '', 'position': 38, 'points': 43}],
                '3': [{'last_name': 'DE WILDE', 'first_name': 'Adam', 'team': 'FCC', 'position': 32, 'points': 49}],
            }
        }
        # Run:
        normalize_rider_and_team_names(all_results)
        # Check:
        assert all_results['v40']['2'][0]['last_name'] == 'DE WILDE-GREY'
        assert all_results['v40']['3'][0]['last_name'] == 'DE WILDE-GREY'

    def test_2026_team_abbreviations(self):
        """Short club names from the round 2 export map onto the full names."""
        # Setup:
        all_results = {
            'u12': {
                '2': [{'last_name': 'FORMBY', 'first_name': 'Osian', 'team': 'SDW', 'position': 1, 'points': 100}],
            },
            'v50': {
                '2': [{'last_name': 'RIMMER', 'first_name': 'Duncan', 'team': 'Morden CC', 'position': 1, 'points': 100}],
            },
            'v40': {
                '2': [{'last_name': 'POPE', 'first_name': 'Steven', 'team': 'SFA', 'position': 1, 'points': 100}],
            },
        }
        # Run:
        normalize_rider_and_team_names(all_results)
        # Check:
        assert all_results['u12']['2'][0]['team'] == 'Southborough & District Whls'
        assert all_results['v50']['2'][0]['team'] == 'Morden Cycle Racing Club'
        assert all_results['v40']['2'][0]['team'] == 'San Fairy Ann CC'

    def test_southborough_short_name(self):
        """Round 3 wrote Southborough for Southborough & District Whls."""
        # Setup:
        all_results = {
            'womens': {
                '3': [{'last_name': 'HUGHES', 'first_name': 'Nicky', 'team': 'Southborough', 'position': 2, 'points': 94}],
            }
        }
        # Run:
        normalize_rider_and_team_names(all_results)
        # Check:
        assert all_results['womens']['3'][0]['team'] == 'Southborough & District Whls'

    def test_bigfoot_youth_and_kingston_are_one_club(self):
        """Bigfoot Youth and Kingston are Bigfoot CC and Kingston Wheelers CC."""
        # Setup:
        all_results = {
            'youth': {
                '1': [{'last_name': 'PLAIL', 'first_name': 'Dylan', 'team': 'Bigfoot Youth Cycle Club Ltd', 'position': 1, 'points': 100}],
            },
            'v40': {
                '1': [{'last_name': 'WATKINS', 'first_name': 'Thomas', 'team': 'Bigfoot CC', 'position': 2, 'points': 94}],
                '2': [{'last_name': 'EGAN', 'first_name': 'Declan', 'team': 'Kingston', 'position': 3, 'points': 90}],
            },
            'v50': {
                '1': [{'last_name': 'MONTAGU', 'first_name': 'Chris', 'team': 'Kingston Wheelers CC', 'position': 4, 'points': 86}],
            },
        }
        # Run:
        normalize_rider_and_team_names(all_results)
        # Check:
        assert all_results['youth']['1'][0]['team'] == 'Bigfoot CC'
        assert all_results['v40']['1'][0]['team'] == 'Bigfoot CC'
        assert all_results['v40']['2'][0]['team'] == 'Kingston Wheelers CC'
        assert all_results['v50']['1'][0]['team'] == 'Kingston Wheelers CC'

    def test_frequency_based_target_selection(self):
        """Test that more frequent names are chosen as targets."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Team A', 'position': 1, 'points': 100}
                ],
                '2': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Team A', 'position': 1, 'points': 100}
                ],
                '3': [
                    {'last_name': 'SMITH', 'first_name': 'Jon', 'team': 'Team A', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # "John" appears twice, "Jon" once - "John" should be the target
        # All should normalize to "John"
        for round_results in all_results['mens'].values():
            for result in round_results:
                assert result['first_name'] == 'John'
    
    def test_multiple_rounds_normalization(self):
        """Test normalization across multiple rounds."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'ANDERSON', 'first_name': 'Luke', 'team': 'Team A', 'position': 1, 'points': 100}
                ],
                '2': [
                    {'last_name': 'ANDERSON', 'first_name': 'Luke', 'team': 'Team A', 'position': 1, 'points': 100}
                ],
                '3': [
                    {'last_name': 'ANDERSEN', 'first_name': 'Luke', 'team': 'Team A', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # ANDERSEN should normalize to ANDERSON (more frequent)
        for round_results in all_results['mens'].values():
            for result in round_results:
                assert result['last_name'] == 'ANDERSON'
    
    def test_team_name_similarity_threshold(self):
        """Test that team names with similarity >= 0.8 are normalized."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Bigfoot', 'position': 1, 'points': 100}
                ],
                '2': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Bigfoot CC', 'position': 1, 'points': 100}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # Similar team names should be normalized
        team1 = all_results['mens']['1'][0]['team']
        team2 = all_results['mens']['2'][0]['team']
        # They should normalize to the same name (frequency or length determines which)
        assert team1 == team2
    
    def test_no_false_matches(self):
        """Test that different people don't get normalized together."""
        all_results = {
            'mens': {
                '1': [
                    {'last_name': 'SMITH', 'first_name': 'John', 'team': 'Team A', 'position': 1, 'points': 100},
                    {'last_name': 'JONES', 'first_name': 'Mary', 'team': 'Team B', 'position': 2, 'points': 94}
                ]
            }
        }
        rider_norms, team_norms = normalize_rider_and_team_names(all_results)
        
        # Different people should remain different
        assert all_results['mens']['1'][0]['last_name'] == 'SMITH'
        assert all_results['mens']['1'][1]['last_name'] == 'JONES'
        assert all_results['mens']['1'][0]['first_name'] == 'John'
        assert all_results['mens']['1'][1]['first_name'] == 'Mary'

