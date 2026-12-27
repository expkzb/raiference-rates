import json
import tempfile
import unittest
from pathlib import Path
from rates import archive, refresh, sources


def sample(day, price=1):
    return dict(at=day+'+00:00', kind='instance', rows=[['A40',48,price]], url='https://example.org')


class PriceTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.latest = self.root/'rates.json'

    def test_partial_failure_preserves_snapshot_and_skips_stale_day(self):
        old = sample('2026-12-31T23:50:00')
        new = sample('2027-01-01T00:05:00',2)
        self.latest.write_text(json.dumps({'Lambda':old}))
        errors = refresh(self.latest, lambda n: None if n=='Lambda' else dict(new,kind=sources[n][1]))
        self.assertEqual(errors,['Lambda'])
        data = json.loads(self.latest.read_text())
        self.assertEqual(data['Lambda'],old)
        self.assertEqual(data['Runpod'],new)
        jan = json.loads((self.root/'history/2027-01.json').read_text())
        self.assertNotIn('Lambda',jan['2027-01-01'])
        self.assertEqual(set(jan['2027-01-01']),set(sources)-{'Lambda'})
        self.assertTrue((self.root/'history/2026-12.json').exists())

    def test_retries_keep_latest_success(self):
        for hour in ('03','06','01','06'):
            archive({'Lambda':sample('2026-12-26T'+hour+':00:00',int(hour))},self.root)
        month=json.loads((self.root/'2026-12.json').read_text())
        self.assertEqual(len(month),1)
        self.assertEqual(month['2026-12-26']['Lambda']['rows'],[['A40',48,6]])

    def test_all_failed(self):
        self.latest.write_text(json.dumps({'Lambda':sample('2026-12-26T00:00:00')}))
        self.assertEqual(refresh(self.latest,lambda _:None),list(sources))
        self.assertEqual(list(json.loads(self.latest.read_text())),['Lambda'])

    def test_reject_mismatched_kinds_and_spot(self):
        data=sample('2026-12-26T03:17:00')
        data['rows'].append(['A40 Spot',48,0.1])
        archive({'Runpod':data,'Modal':data,'Lambda':dict(data,kind='managed')}, self.root)
        day=json.loads((self.root/'2026-12.json').read_text())['2026-12-26']
        self.assertEqual(list(day),['Runpod'])
        self.assertEqual(day['Runpod']['rows'],[['A40',48,1]])

    def test_all_fixed_billing_types(self):
        records={}
        for name,(_,kind) in sources.items():
            record=dict(sample('2026-12-27T12:30:00'),kind=kind)
            record['rows'].extend([['A40 '+tag,48,0.1] for tag in
                                   ['Spot','preemptible','interruptible','auction','bid price']])
            records[name]=record
        archive(records,self.root)
        day=json.loads((self.root/'2026-12.json').read_text())['2026-12-27']
        self.assertEqual(set(day),set(sources))
        for name,record in day.items():
            self.assertEqual(record['kind'],sources[name][1])
            self.assertEqual(record['rows'],[['A40',48,1]])
