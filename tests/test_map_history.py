import unittest
from pathlib import Path
from map_history import summarize
from roster_watch import latest_roster
from tests.test_roster_watch import roster_text


def match(fid, end, map_id=5, team=1, winner=1, ranked=True):
    me = {'Id': 1, 'OldRating': 2000 if ranked else 0, 'NewRating': 2010 if ranked else 0}
    if team is not None:
        me['TeamId'] = team
    data = {'EndTime': end, 'MapId': map_id, 'Data': {'1': me}}
    if winner is not None:
        data['WinnerTeam'] = winner
    return {'matchId': str(fid), 'data': data}


class MapHistoryTests(unittest.TestCase):
    def test_last_30_ranked_first_then_map_filter_not_last_30_on_map(self):
        rows = [match(i, i, map_id=5 if i % 2 else 16, winner=1 if i % 3 else 0) for i in range(1, 41)]
        rows += [match(100+i, 100+i, ranked=False) for i in range(5)]
        result = summarize(rows, '1', 'Airport')
        expected = [i for i in range(11, 41) if i % 2]
        self.assertEqual(result['map_history_sample'], 30)
        self.assertEqual(result['map_wins'], sum(i % 3 != 0 for i in expected))
        self.assertEqual(result['map_losses'], sum(i % 3 == 0 for i in expected))

    def test_current_future_duplicates_and_spectators_excluded(self):
        rows = [match(1, 10), match(1, 10), match(2, 20), match(3, 30), match(4, 5, team=100)]
        result = summarize(rows, '1', 'Airport', before=25, exclude_fight='2')
        self.assertEqual((result['map_history_sample'], result['map_wins']), (1, 1))

    def test_defaults_require_complete_five_vs_five_and_unknown_outcomes_stay_unknown(self):
        row = match(1, 10, team=None, winner=None)
        self.assertEqual(summarize([row], '1', 'Airport')['map_unknown'], 1)
        row['data']['Data'].update({str(i): {'Id': i, **({'TeamId': 1} if i > 5 else {})} for i in range(2, 11)})
        self.assertEqual(summarize([row], '1', 'Airport')['map_wins'], 1)

    def test_airport_and_airbase_are_not_confused_and_unknown_map_not_guessed(self):
        rows = [match(1, 10, map_id=9)]
        self.assertEqual(summarize(rows, '1', 'Airport')['map_wins'], 0)
        self.assertEqual(summarize(rows, '1', 'Airbase')['map_wins'], 1)
        self.assertIsNone(summarize(rows, '1', 'Unknown new map')['map_wins'])

    def test_map_follows_correct_fight_and_does_not_carry_to_next_game(self):
        text = 'Log: Start loading battle... map: Klaipeda, scenario: Klaipeda_network\n' + roster_text()
        roster, _ = latest_roster(text, Path('game.log'))
        self.assertEqual(roster.data()['map_name'], 'Klaipeda')
        roster, _ = latest_roster(text + roster_text(fight=11, own_team='Bravo'), Path('game.log'))
        self.assertEqual(roster.map_name, '')
        self.assertEqual(roster.own_team, 'Bravo')
