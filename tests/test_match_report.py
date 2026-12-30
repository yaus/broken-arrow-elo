import unittest
from unittest.mock import Mock
import match_report as m

class ReportTests(unittest.TestCase):
    def setUp(self):
        self.players = [dict(id=i,name=str(i),team='Alpha' if i<6 else 'Bravo') for i in range(1,11)]
        self.rows = {str(i):dict(Id=i,TeamId=int(i>5),OldRating=1500,NewRating=1510) for i in range(1,11)}
        self.http = Mock()
        self.http.get.return_value = dict(Data=self.rows,EndTime=1750000000)

    def fetch(self,state='ended'):
        return m.fetch_report(dict(match_state=state,fight_id='100'),self.players,self.http)

    def test_active_and_cancelled_skip_network(self):
        for state in ('','likely_cancelled'):
            self.assertFalse(self.fetch(state))
        self.http.get.assert_not_called()

    def test_no_report(self):
        self.http.get.side_effect = m.core.ToolError('404')
        self.assertFalse(self.fetch())

    def test_reject_mismatch(self):
        for field,value in [('Id',9),('TeamId',1),('OldRating',None),('NewRating','NaN')]:
            old=self.rows['1'][field]
            self.rows['1'][field]=value
            self.assertFalse(self.fetch())
            self.rows['1'][field]=old
        self.rows.pop('1')
        self.assertFalse(self.fetch())

    def test_priority_and_delta(self):
        report=self.fetch()
        self.http.get.assert_called_once()
        row=m.attach(m.core.Result('test',player_id='2',elo=1700,status='current_elo'),report)
        self.assertEqual((row.elo,row.match_elo_before,row.match_elo_after),(1700,1500,1510))
        row=m.attach(m.core.Result('test',player_id='2',status='lookup_failed'),report)
        self.assertEqual((row.status,row.elo,row.match_report_id),('historical_fallback',1510,'100'))

class PersonalStatsTests(unittest.TestCase):
    def test_ranked_counts(self):
        for counters,expected in [
            (dict(winsCount=6,losesCount=3,leavesCount=1),(6,1)),
            (dict(winsCount=6,losesCount=4),(6,0)),
            (dict(winsCount=6,losesCount=2),(6,None)),
            (dict(winsCount=11),(None,None)),
            (dict(winsCount=7,leavesCount=4),(None,None))]:
            http=Mock()
            http.get.return_value=dict(name='Player',statisticByLobbyType=dict(Rating=dict(fightsCount=10,**counters)))
            row=m.core.Result('Player',provider='BattleGroup',steam_id='76500000000000009')
            m.core.Lookup(http).personal_stats(row)
            self.assertEqual((row.ranked_wins,row.ranked_leaves),expected)

    def test_reject_unmatched_stats(self):
        http=Mock()
        http.get.return_value=dict(name='Other',statisticByLobbyType=dict(Rating=dict(fightsCount=10,winsCount=8)))
        row=m.core.Result('Player',provider='BattleGroup',steam_id='76500000000000009')
        self.assertFalse(m.core.Lookup(http).personal_stats(row))
        self.assertIsNone(row.ranked_wins)
