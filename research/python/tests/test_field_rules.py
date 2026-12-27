import random,unittest
from zeroduel.effect_field import Actor, naive
from zeroduel.field_rules import *

class RuleGateTests(unittest.TestCase):
    def test_ordered_counterexample(self):
        self.assertEqual(apply_ordered(95,[-20,20],100),(95,(75,95)))
        self.assertEqual(apply_ordered(95,[20,-20],100),(80,(100,80)))
        self.assertEqual(apply_tick(95,(20,20),100),95)
    def test_exact_tick_sequences_and_movement(self):
        rng=random.Random(37)
        hp=tuple(rng.randrange(101) for _ in range(67))
        ref=hp
        initial=hp
        history=[]
        actors_by_tick=[]
        for step in range(20):
            actors=[Actor(i%2,rng.randrange(29),rng.randrange(29),rng.randrange(12),
                          rng.randrange(16),rng.randrange(2)) for i in range(len(hp))]
            actors_by_tick.append(actors)
            hp,pairs=field_tick(actors,29,hp,100)
            ref,rpairs=reference_tick(actors,29,ref,100)
            self.assertEqual((hp,pairs),(ref,rpairs))
            self.assertEqual(tiled(actors,29)[0],rpairs)
            history.append(hp)
        replay=initial
        for actors,expected in zip(actors_by_tick,history):
            replay,_=field_tick(actors,29,replay,100,group=3)
            self.assertEqual(replay,expected)
    def test_boundary_and_channel(self):
        actors=[Actor(0,0,0,1,9,0),Actor(1,1,1,0,1,1),
                Actor(1,2,1,0,1,1),Actor(0,0,1,0,2,1)]
        hp,pairs=field_tick(actors,4,(100,100,100,95),100)
        self.assertEqual(pairs,((0,0),(9,1),(0,1),(0,2)))
        self.assertEqual(hp,(100,92,100,97))
    def test_malformed_input(self):
        for a in (Actor(0,1,1,0,-1,0),Actor(0,1,1,0,MAX_POWER+1,0),
                  Actor(0,4,0,1,5,0),Actor(1,0,0,4,4,0)):
            with self.assertRaises(ValueError): field_tick([a],4,(100,),100)

if __name__=="__main__":unittest.main()
