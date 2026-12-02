"""V2 behavior checks against the actual 4000-work catalog, no study writes."""
import hashlib,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'backend'))
from recsys import RecommendationService
from discovery import Discovery


class TestDiscovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc=RecommendationService(auto_build=False);cls.d=Discovery(cls.svc,ROOT)
        cls.seeds=['jw_tm92641','jw_ts4','jw_tm134967','jw_ts3371']

    def test_category_boundaries_and_unique_results(self):
        for seed in self.seeds:
            for exploration in [0,.5,1]:
                r=self.d.recommend(seed,exploration,min_rating=6)
                all_ids=[]
                for lane in ['same','cross']:
                    items=r['lanes'][lane]['items'];self.assertEqual(len(items),5)
                    for x in items:
                        wid=x['work_id'];all_ids.append(wid)
                        self.assertEqual(self.d.fs.category_of[wid]==self.d.fs.category_of[seed],lane=='same')
                        self.assertTrue(x['reason'] and x['evidence'])
                        self.assertGreaterEqual(self.d.raw[wid]['imdb_score'],6)
                self.assertEqual(len(set(all_ids)),10);self.assertNotIn(seed,all_ids)

    def test_actual_slider_membership_changes(self):
        for seed in self.seeds:
            a=self.d.recommend(seed,0,min_rating=6);b=self.d.recommend(seed,1,min_rating=6)
            old={x['work_id'] for lane in a['lanes'].values() for x in lane['items']}
            new={x['work_id'] for lane in b['lanes'].values() for x in lane['items']}
            self.assertGreater(len(new-old),0,seed)

    def test_another_batch_excludes_all_previous_works(self):
        for seed in self.seeds:
            r=self.d.recommend(seed,min_rating=6)
            excluded={x['work_id'] for lane in r['lanes'].values() for x in lane['items']}
            nxt=self.d.recommend(seed,min_rating=6,exclude=excluded)
            for lane in nxt['lanes'].values():
                self.assertEqual(len(lane['items']),5)
                self.assertFalse(excluded & {x['work_id'] for x in lane['items']})

    def test_horror_filter(self):
        for seed in self.seeds:
            r=self.d.recommend(seed,1,avoid_horror=True)
            for lane in r['lanes'].values():
                for x in lane['items']:self.assertNotIn('horror',self.d.raw[x['work_id']]['genres'])

    def test_ambitious_musician_and_metaphorical_nightmare_not_dreams(self):
        titles=['Carole & Tuesday','Eurovision Song Contest: The Story of Fire Saga','Silver Skates','Anek','Visaranai','Kid Cosmic','The Witcher: Nightmare of the Wolf']
        for w in self.d.raw.values():
            if w['title'] in titles:self.assertNotIn('梦境与潜意识',self.d.motifs[w['work_id']],w['title'])

    def test_cancer_alone_does_not_promote_medical_sitcom(self):
        r=self.d.recommend('jw_ts4',min_rating=6)
        ids={x['work_id'] for lane in r['lanes'].values() for x in lane['items']}
        self.assertNotIn('jw_ts57464',ids)

    def test_invalid_parameters(self):
        for value in [-.1,1.1,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):self.d.recommend(self.seeds[0],value)

    def test_frozen_v1_and_raw_catalog_preserved(self):
        # Course archive: compare sanitized replay fixtures; original-content proof is stored separately.
        checks=json.loads((ROOT/'provenance/feedback_v1_20261127/preserved_sha256.json').read_text(encoding='utf8'))
        for path,digest in checks.items():self.assertEqual(hashlib.sha256((ROOT/path).read_bytes()).hexdigest(),digest,path)

    def test_all_catalog_has_chinese_descriptions(self):
        c=json.loads((ROOT/'web/catalog_zh.json').read_text(encoding='utf8'))
        self.assertEqual(set(c),set(self.d.raw))
        for wid,w in c.items():self.assertRegex(w['synopsis_zh'],r'[\u3400-\u9fff]',wid)


if __name__=='__main__':unittest.main(verbosity=2)
