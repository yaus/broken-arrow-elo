from pathlib import Path
import tempfile
import unittest

from roster_watch import LogRosterWatcher, latest_roster, match_outcome


def roster_text(fight=10, own_team='Alpha', persona='Me', own_id=99, duplicate_self=False):
    other = 'Bravo' if own_team == 'Alpha' else 'Alpha'
    players = [(own_id, persona, own_team)] + [(i, f'Ally{i}', own_team) for i in range(1, 5)]
    players += [(100 + i, persona if duplicate_self and i == 0 else f'Enemy{i}', other) for i in range(5)]
    return (f'Log: GetPersonaName   {persona}\nLog: FID:{fight} v1.2.2 - {persona}\n'
            '[2026-10-29 18:04:00.123]\nLog: Player list: \n' +
            ''.join(f'ID: {pid}, Name: {name}, Team: {team}\n' for pid, name, team in players))


class RosterWatchTests(unittest.TestCase):
    def test_deck_at_loading(self):
        for name, expected in [('US_Marine', 'USA'), ('ru_VDV', 'RUS'), ('null', ''),
                               ('US_DEFAULT_DECK', ''), ('Custom', ''), ('RU_', '')]:
            text = ('Log: Deck set to: US_previous\nLog: Deck set to: ' + name +
                    '\nLog: Start loading battle... map: Test, scenario: A\n' + roster_text() +
                    'Log: Deck set to: RU_later\n')
            row = latest_roster(text, Path('test.log'))[0]
            self.assertEqual(row.data()['deck_faction'], expected)
            self.assertEqual(row.battle_deck, name)

    def test_no_stale_deck(self):
        load = 'Log: Start loading battle... map: Test, scenario: A\n'
        first = 'Log: Deck set to: RU_Test\n' + load + roster_text()
        for prefix in [first, first + load, 'Log: Deck set to: US_Test\n',
                       'Log: Deck set to: US_Test\n' + load + load, 'Chat: Log: Deck set to: RU_Test\n' + load]:
            self.assertEqual(latest_roster(prefix + roster_text(11), Path('test.log'))[0].deck_faction, '')

    def test_alt_header_name(self):
        import broken_arrow_elo as app
        text = roster_text(own_team='Bravo', persona='Test Pilot?').replace('Test Pilot?', 'Σδοκιμή', 1).replace('v1.2.2 - Test Pilot?', 'v1.5.0.2 - Test Pilot? (2026-10-29 22:04)')
        roster, _ = latest_roster(text, Path('match.log'))
        self.assertEqual((roster.own_id, roster.own_team), (99, 'Bravo'))
        for bad in [text.replace('Σδοκιμή', 'Enemy0'), text.replace('Enemy1', 'Test Pilot?')]:
            self.assertIsNone(latest_roster(bad, Path('match.log'))[0])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'match.log').write_text(text, encoding='utf8')
            ids = app.correlate_roster([f'Enemy{i}' for i in range(5)], root/'20261029180400_1.jpg', [root])[1]
            self.assertEqual(len(ids), 5)

    def outcome_text(self, end='18:05:55', points=1000, fight=10):
        return (roster_text(fight=fight) +
            '[2026-10-29 18:04:00.123]\nLog: [NET_ROOM] Network lifecycle | Stage=Game | Action=Entered | RoomType=GameRoom | FightId=' + str(fight) + ' | Status=WaitClients\n' +
            f'[2026-10-29 {end}.123]\nLog: [NET_ROOM] Network traffic history | Cause=MatchEnded | FightId={fight}\n' +
            f'Log: TOTAL POINTS: {points}\n')

    def test_early_end_with_initial_points_is_likely_cancelled_with_all_names_present(self):
        roster, _ = latest_roster(self.outcome_text(), Path('match.log'))
        self.assertEqual(roster.match_state, 'likely_cancelled')
        self.assertEqual(roster.data()['unreadable_player_ids'], [])
        self.assertIn('115 seconds', roster.match_state_reason)
        self.assertIn('does not provide an explicit', roster.match_state_reason)

    def test_regular_end_or_changed_score_is_not_called_cancelled(self):
        for text in [self.outcome_text(end='18:24:00'), self.outcome_text(points=1050)]:
            roster, _ = latest_roster(text, Path('match.log'))
            self.assertEqual(roster.match_state, 'ended')

    def test_quick_search_cancellation_and_other_fights_do_not_cancel_current_game(self):
        text = self.outcome_text(fight=9) + roster_text(fight=10) + 'Log: [QUICK_SEARCH] Status changed. Old=Searching, New=Cancelling\n'
        roster, _ = latest_roster(text, Path('match.log'))
        self.assertEqual(roster.fight_id, '10')
        self.assertEqual(roster.match_state, '')

    def test_match_end_without_room_entry_is_not_guessed(self):
        lines = ['Log: FID:10', '[2026-10-29 18:06:00.000]',
            'Log: [NET_ROOM] Network traffic history | Cause=MatchEnded | FightId=10', 'Log: TOTAL POINTS: 1000']
        self.assertEqual(match_outcome(lines, '10')[0], 'ended')
    def test_blank_teammate_name_is_exposed_even_when_all_enemies_are_named(self):
        text = roster_text().replace('Name: Ally1,', 'Name: ,')
        roster, _ = latest_roster(text, Path('match.log'))
        self.assertEqual(roster.data()['unreadable_player_ids'], ['1'])
        self.assertTrue(all(roster.data()['names']))
        fixed, _ = latest_roster(roster_text(), Path('match.log'))
        self.assertEqual(fixed.data()['unreadable_player_ids'], [])
    def test_log_names_preserve_symbols_emoji_and_mixed_scripts_by_id(self):
        names = ['★彡玩家彡★', '👩\u200d🚀', '|||', '⚔️𝔸ce♛', 'Игрок・玩家・لاعب']
        text = roster_text(persona='♛Me👑')
        for index, name in enumerate(names):
            text = text.replace(f'Enemy{index}', name)
        roster, notice = latest_roster(text, Path('match.log'))
        self.assertEqual(notice, '')
        self.assertEqual(roster.own_name, '♛Me👑')
        self.assertEqual(roster.data()['names'], names)
        self.assertEqual([p['id'] for p in roster.enemies], list(range(100, 105)))

    def test_enemy_team_is_relative_to_local_player_not_fixed_alpha(self):
        for own_team in ['Alpha', 'Bravo']:
            roster, notice = latest_roster(roster_text(own_team=own_team), Path('match.log'))
            self.assertEqual(roster.own_id, 99)
            self.assertTrue(all(p['team'] != own_team for p in roster.enemies))
            self.assertEqual([p['id'] for p in roster.enemies], list(range(100, 105)))
            self.assertEqual(notice, '')

    def test_ambiguous_or_missing_persona_does_not_choose_a_team(self):
        ambiguous = roster_text(duplicate_self=True)
        missing = roster_text().replace('Log: GetPersonaName   Me\n', '')
        for text in [ambiguous, missing]:
            roster, notice = latest_roster(text, Path('match.log'))
            self.assertIsNone(roster)
            self.assertIn('ambiguous', notice)

    def test_known_local_id_handles_duplicate_name_in_later_match(self):
        text = roster_text() + roster_text(fight=11, own_team='Bravo', duplicate_self=True)
        roster, _ = latest_roster(text, Path('match.log'))
        self.assertEqual(roster.own_team, 'Bravo')
        self.assertEqual(roster.own_id, 99)
        self.assertEqual(roster.fight_id, '11')

    def test_partial_or_duplicate_id_roster_is_rejected(self):
        for text in [roster_text().rstrip('\n'), roster_text().replace('ID: 104,', 'ID: 100,')]:
            roster, _ = latest_roster(text, Path('match.log'))
            self.assertIsNone(roster)

    def test_new_match_without_roster_invalidates_previous_match(self):
        roster, _ = latest_roster(roster_text() + 'Log: FID:11 v1.2.2 - Me\n', Path('match.log'))
        self.assertIsNone(roster)

    def test_repeated_roster_same_match_is_deduplicated_but_rematch_is_new(self):
        a, _ = latest_roster(roster_text(), Path('match.log'))
        b, _ = latest_roster(roster_text() * 2, Path('match.log'))
        c, _ = latest_roster(roster_text(fight=11), Path('match.log'))
        self.assertEqual(a.key, b.key)
        self.assertNotEqual(a.key, c.key)

    def test_duplicate_enemy_names_keep_separate_ids(self):
        roster, _ = latest_roster(roster_text().replace('Enemy1', 'Enemy0'), Path('match.log'))
        self.assertEqual(len(roster.enemies), 5)
        self.assertEqual(roster.data()['row_players'][1]['id'], 101)

    def test_watcher_handles_append_truncation_and_new_session(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / 'Gamelog_1.log'
            text = roster_text()
            path.write_text(text[:-4], encoding='utf-8')
            watcher = LogRosterWatcher()
            self.assertIsNone(watcher.poll([folder]))
            path.write_text(text, encoding='utf-8')
            first = watcher.poll([folder])
            self.assertEqual(first.own_id, 99)
            self.assertIs(first, watcher.poll([folder]))
            path.write_text('Log: GetPersonaName   Other\n', encoding='utf-8')
            self.assertIsNone(watcher.poll([folder]))
            second = folder / 'Gamelog_2.log'
            second.write_text(roster_text(persona='Other', own_id=77), encoding='utf-8')
            self.assertEqual(watcher.poll([folder]).own_id, 77)


if __name__ == '__main__':
    unittest.main()
