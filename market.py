"""Gem Market: settle the full action, then end at the first trigger. Run run_games.py."""
import argparse, itertools, json, math, random, time
from collections import Counter
import numpy as np

COLORS = ['red','blue','green','yellow','black','white']
TRACKS=np.array([
 [-15,-13,-11,-9,-7,-5,-3,-1,1,3,5,7,9,11,13,15,17],
 [-20,-15,-10,-10,-5,-5,-5,0,0,0,5,5,15,15,15,25,25],
 [-15,12,-8,6,-3,4,-2,1,5,1,3,7,2,9,-4,10,20],
 [-34,-21,-13,-8,-5,-3,-2,-1,1,1,2,3,5,8,13,21,34],
 [-64,-32,-16,-8,-4,-2,-1,0,0,0,1,2,4,8,16,32,64],
 [4]*17])
BASE=np.array([25,20,15,10,4,12])
# 60 cards: 36 fixed, 16 mixed, 8 dice-only. Black is never printed.
CARD_SPECS=[
 ('RRR',0,5),('BBB',0,5),('GG',0,4),('YY',0,4),('WW',0,4),
 ('RBG',0,3),('RBY',0,3),('RBW',0,3),('GY',0,2),('RB',0,3),
 ('RR',1,4),('BB',1,3),('G',1,3),('Y',1,3),('W',1,3),
 ('',2,6),('',3,2)]
LETTERS='RBGYKW'
CARDS=[]
for letters,d,n in CARD_SPECS:
    count=np.array([letters.count(c) for c in LETTERS])
    CARDS.extend([(count,d)]*n)
assert len(CARDS)==60
# All legal single and two different target operations. Pair costs can share a color.
SINGLES=[(target,cost,sign*(2 if target==cost else 1)) for target in (0,1,2,4) for cost in range(6) for sign in (-1,1)]
OPS=[(a,) for a in SINGLES]+[(a,b) for a,b in itertools.combinations(SINGLES,2) if a[0]!=b[0]]
M=len(OPS)
COST=np.zeros((M,6),dtype=int); MOVE=np.zeros((M,6),dtype=int)
for i,op in enumerate(OPS):
    for t,c,d in op: COST[i,c]+=1; MOVE[i,t]=d
SINGLE_MASK=COST.sum(axis=1)==1
TARGS=MOVE!=0
MATCH=np.zeros_like(TARGS)
for i,op in enumerate(OPS):
    for t,c,d in op: MATCH[i,t]=(t==c)
# E[min(Binomial(n,1/6), available)] for up to 5 dice.
DICE_E=np.zeros((6,6))
for n in range(6):
    for avail in range(6):
        DICE_E[n,avail]=sum(min(k,avail)*math.comb(n,k)*(1/6)**k*(5/6)**(n-k) for k in range(n+1))
# Heuristic weights: future planning, rival weighting, relative preference for manipulation.
# future valuation, rival weight, manipulation preference, price-volatility aversion, dice-risk aversion.
POLICIES={
 'balanced':(.65,.85,0.,0.,0.),
 'collector':(.65,.70,-1.35,0.,0.),
 'speculator':(.92,.85,0.,0.,0.),
 'manipulator':(.65,1.05,1.35,0.,0.),
 'cautious':(.48,.85,0.,.22,.30),
 'black_hunter':(.72,.85,0.,0.,0.),
 'diversified':(.65,.85,0.,0.,.08),
 'concentrator':(.72,.85,0.,0.,0.),
 'defender':(.62,1.28,.35,0.,0.),
 'closer':(.65,.85,0.,0.,0.),
}
def compositions(k,n):
    if k==1:yield (n,);return
    for x in range(n+1):
        for rest in compositions(k-1,n-x):yield (x,)+rest
DICE_OUTCOMES={}
for d in range(6):
    arr=np.array(list(compositions(6,d)),int)
    p=np.array([math.factorial(d)/math.prod(math.factorial(int(v)) for v in row)/6**d for row in arr])
    assert abs(p.sum()-1)<1e-10
    DICE_OUTCOMES[d]=(arr,p)
SET_POINTS = 0
YELLOW_POINTS = 0
SET_COLORS = [0, 1, 2, 3, 5]
TIE_WIN_VALUE = 0.05

def bonus_value(h, build=0.0):
    white = h[...,5]
    counts = h[...,SET_COLORS]
    sets = counts.min(axis=-1)
    exact = 7 * (white // 3) + 3 * sets
    return exact if not build else exact + build * ((7/3) * (white % 3) + .6 * (counts > sets[...,None]).sum(axis=-1))

def terminal_card_score(base, lead, tied_rivals, rem, dice, printed, exp_gain,
                        forecast_prices, prices, at_limit, current, build, before_value, before_exact):
    """Ending branches score actual prices against memory; other branches keep the original heuristic.
    An arctan maps a continuation point margin to a bounded utility, with scale 10.
    Its inverse returns the same units used to compare market operations.
    """
    can_end = at_limit or sum(sorted(rem)[:2]) <= dice
    faces, weights = DICE_OUTCOMES[dice]
    gain = printed + np.minimum(faces, rem)
    after_hands = current + gain
    bonuses = bonus_value(after_hands, build) - before_value
    mean_bonus = float(weights @ bonuses) if np.ndim(bonuses) else float(bonuses)
    base += mean_bonus
    if not can_end:
        return base, 0.0, None
    ends = np.ones(len(faces), dtype=bool) if at_limit else ((faces >= rem).sum(axis=1) >= 2)
    margins = lead + gain @ prices + bonus_value(after_hands) - before_exact
    # A unique win is the shared goal. A tie is only a small fallback.
    win_share = (margins > 0) + (margins == 0) * TIE_WIN_VALUE
    end_chance = float(weights[ends].sum())
    end_value = float(weights[ends] @ win_share[ends])
    continues = ~ends
    value = end_value
    if continues.any():
        delta = (gain[continues] - exp_gain) @ forecast_prices
        if np.ndim(bonuses):
            delta += bonuses[continues] - mean_bonus
        cont = 0.5 + np.arctan((lead + base + delta) / 10.0) / math.pi
        value += float(weights[continues] @ cont)
    value = min(1 - 1e-6, max(1e-6, value))
    equivalent = 10.0 * math.tan(math.pi * (value - 0.5)) - lead
    return equivalent, min(end_chance, 1.0), min(1.0, end_value / end_chance)

def bias_value(policy,h,progress):
    # Soft portfolio preference fades to zero at scoring, with no hidden-information access.
    if policy=='diversified':
        return (1-progress)*(.65*np.minimum(h,1).sum(axis=-1)-.13*np.minimum(np.maximum(h-2,0),5).__pow__(2).sum(axis=-1))
    if policy=='concentrator':
        return (1-progress)*.95*np.minimum(h[...,:5],7).max(axis=-1)
    return 0.

VOL=np.zeros_like(TRACKS,dtype=float)
FUT=np.zeros_like(TRACKS,dtype=float)
for c in range(6):
    for p in range(17):
        nearby=TRACKS[c,max(0,p-2):min(17,p+3)]
        FUT[c,p]=.55*nearby.mean()+.45*nearby.max()
# Extra future upside for initially flat/cheap assets as tools and investments.
FLOOR=2.5

def values(pos, future, progress):
    now=TRACKS[np.arange(6),pos]
    forecast=FUT[np.arange(6),pos]
    return (1-future)*now+future*(.70*forecast+.30*np.maximum(now,FLOOR))+(1-progress)*.65

def card_kind(f,d,w=0):
    if w:return "wild"
    k=int(f.sum()); mono=int((f>0).sum())==1
    if k==0:return 'dice_only'
    if d==0:return f'fixed{k}_'+('mono' if mono else 'multi')
    if k==1:return 'mixed1'
    return 'mixed2_'+('mono' if mono else 'multi')

def adaptive_policy(current,rivals,stock,supply,pos,market,progress,remaining,trigger,n,prior,last,noise):
    """Context-dependent strategy choice using only own gems, public board and remembered rivals."""
    now=TRACKS[np.arange(6),pos]
    size=int(current.sum()); early=1-progress; late=progress
    rival_scores=rivals@now + bonus_value(rivals)
    # self row is excluded by caller, not an artificial 0-point competitor.
    lead=float(current@now+bonus_value(current)-max(rival_scores))
    ahead=float(np.clip(lead/12,0,1)); behind=float(np.clip(-lead/12,0,1))
    up=np.array([TRACKS[c,max(0,i-2):min(17,i+3)].max()-now[c] for c,i in enumerate(pos)])
    down=np.array([now[c]-TRACKS[c,max(0,i-2):min(17,i+3)].min() for c,i in enumerate(pos)])
    risk=float(np.clip((current@down + current@np.maximum(-now,0)*.5)/23,0,1))
    potential=float(np.clip(current@up/24,0,1))
    count=float(np.clip(size/6,0,1))
    low=1-float(np.clip(size/4,0,1))
    concentrate=float(current[:5].max()/max(1,size))
    promising=float(np.clip(max(current[:5]*np.maximum(now[:5]+up[:5],0))/20,0,1))
    distinct=float((current>0).sum()/6)
    # Immediate gain from a legal single-price move, including payment and a rival's possible loss.
    pp=np.clip(pos+MOVE[SINGLE_MASK],0,16)
    costs=COST[SINGLE_MASK]; legal=(costs<=current).all(axis=1)&(pp!=pos).any(axis=1)
    opp=rivals[int(np.argmax(rival_scores))]
    benefit=0.; attack=0.
    if legal.any():
        new=TRACKS[np.arange(6),pp[legal]]
        own_change=((current-costs[legal])*new).sum(axis=1)-current@now
        own_change += bonus_value(current-costs[legal]) - bonus_value(current)
        opp_change=opp@(new-now).T
        benefit=float(np.clip(max(own_change-opp_change)/18,0,1))
        attack=float(np.clip(max(-opp_change)/18,0,1))
    best_dice=max(CARDS[c][1]+(2 if j==0 else 1 if j==1 else 0) for j,c in enumerate(market))
    black_access=(stock[4]>0)*best_dice/5
    black_up=float(np.clip((max(now[4],0)+up[4]+3)/22,0,1))
    near=float(trigger is not None or remaining<=n or ((stock==0).sum()>=1 and (stock<=2).sum()>=2))
    # Each score expresses the attractiveness of a thinking mode, not an action.
    prefs={
      'balanced':.88 + .18*(1-abs(2*progress-1)),
      'collector':.28 + .82*early+.87*low+.12*ahead,
      'speculator':.46+.65*early+.75*potential+.15*behind,
      'manipulator':.35+.85*benefit+.45*late+.15*count,
      'cautious':.48+.66*risk+.46*ahead*late+.10*count,
      'black_hunter':.42+.65*black_access+.55*black_up+.36*early+.20*(current[4]>0),
      'diversified':.45+.75*concentrate*(1-promising)+.36*risk+.25*early+.10*(1-distinct),
      'concentrator':.42+.77*promising+.42*concentrate+.24*early,
      'defender':.43+.68*behind+.65*attack+.44*late,
      'closer':.22+.67*near+.83*ahead*late+.20*late,
    }
    # Small stable personal bias and bounded decision noise avoid identical AIs.
    # No opponent true holdings, hidden cards, or future die outcomes are read.
    for k in prefs:prefs[k]+=.12*(k==prior)+.07*(k==last)+noise.uniform(-.16,.16)
    return max(prefs,key=prefs.get)

def play(rng,n=4,rounds=10,supply=BASE,bonus=(2,1),two=True,homogeneous=False,memory=.8,closing=False,acq_end=None,guard=0,empty_end=None,mode="simultaneous", low_end=None, near_end=None, lineup=None, order="fixed", final_auction=False, exclude_black=False, min_acq=0, late_round=0, hard_round=0, trace=False, adaptive_players=0):
    history=[]; trigger_state=None
    end_mask=np.array([True,True,True,True,not exclude_black,True]); trigger_colors=[]; wild_colors=np.zeros(6,int); wild_taken=0
    noise=np.random.default_rng(rng.getrandbits(64)); deck=list(range(len(CARDS))); rng.shuffle(deck); market=deck[:6]; cursor=6
    stock=supply.copy(); hands=np.zeros((n,6),int); estimates=np.zeros((n,n,6),int)
    center=TRACKS.shape[1]//2;end=2*center;pos=np.full(6,center,int)
    policies=list(lineup) if lineup is not None else (['balanced']*n if homogeneous else rng.choices(list(POLICIES),k=n))
    rng.shuffle(policies)
    adaptive=set(range(n)) if adaptive_players==n else set(rng.sample(range(n),adaptive_players)) if adaptive_players else set()
    active_modes=list(policies); mode_counts=[Counter() for _ in range(n)]; phase_counts={k:Counter() for k in ('early','middle','late')}; mode_switches=np.zeros(n,int); mode_turns=np.zeros(n,int)
    # Small differences among players of the same personality, without color preferences.
    traits=[(f+noise.uniform(-.035,.035),r+noise.uniform(-.035,.035),b+noise.uniform(-.15,.15),v,d) for f,r,b,v,d in (POLICIES[p] for p in policies)]
    player_acq=np.zeros(n,int);player_ops=np.zeros(n,int);player_dice=np.zeros(n,int)
    action=Counter(); picks=np.zeros(6,int); empty_turns=np.zeros(6,int)
    ever_empty=np.zeros(6,bool); ever_edge=np.zeros(6,bool); ever_monopoly=np.zeros(6,bool)
    missed=0; dice_total=0; goods=0; returns=0; zero_cards=0; edge_final=0; fully_empty=0
    acquired=np.zeros(6,int); paid=np.zeros(6,int); targets=np.zeros(6,int); maxdist=np.zeros(6,int); min_stock=int(stock.sum()); low_stock_turns=0
    trigger_actor=None; trigger_actor_leading=False; trigger=None; trigger_turn=None; max_empty=0; max_ever=0; trigger_acq=None; last_before=None; last_changed=False; pending=np.zeros(6,int)
    pick_types=Counter(); chosen_patterns=Counter(); offered_groups=Counter(); chosen_groups=Counter(); price_changes=np.zeros(6,int); abs_changes=np.zeros(6,int); paid_negative=np.zeros(6,int); paid_zero=np.zeros(6,int); peak_black=0; changed_turns=0; move_spaces=np.zeros(6,int)
    for turn in range(n*rounds if acq_end is None else 6*acq_end+n):
        event_card=None; roll_faces=[]; op_details=None
        prev_pos=pos.copy(); prev_prices=TRACKS[np.arange(6),prev_pos]
        rnum,slot=divmod(turn,n)
        late_active=bool(late_round and turn+1>=late_round*n)
        hard_active=bool(hard_round and turn+1>=hard_round*n)
        if order=="rotate":player=(slot+rnum)%n
        elif order=="snake":player=slot if rnum%2==0 else n-1-slot
        else:player=slot
        current=hands[player]; policy=policies[player]; future_w,rival_w,op_bias,vol_averse,dice_averse=traits[player]
        progress=turn/(n*rounds-1) if acq_end is None else min(1,action["acquire"]/acq_end)
        if empty_end is not None:
            count=int(((stock==0)&end_mask).sum()) if mode=="simultaneous" else int((ever_empty&end_mask).sum())
            progress=max(progress,min(1,count/empty_end)*(min(1,action['acquire']/min_acq) if min_acq else 1))
            if trigger is not None:progress=1
        if late_active and (stock[[0,1,2,3,5]]==0).any():progress=1
        if hard_round and rnum>=hard_round-3:progress=max(progress,min(1,(turn+1-(hard_round-3)*n)/(3*n)))
        if low_end is not None: progress=max(progress,min(1,(supply.sum()-stock.sum())/(supply.sum()-low_end)))
        if near_end is not None: progress=max(progress,min(1,((stock<=1).sum())/near_end))
        if trigger is not None:progress=1
        if player in adaptive:
            others=np.delete(estimates[player],player,axis=0)
            policy=adaptive_policy(current,others,stock,supply,pos,market,progress,max(0,acq_end-action["acquire"]) if acq_end is not None else n*rounds-turn,trigger,n,policies[player],active_modes[player],noise)
            if mode_turns[player] and policy!=active_modes[player]:mode_switches[player]+=1
            active_modes[player]=policy
            original=POLICIES[policies[player]]
            new=POLICIES[policy]
            future_w,rival_w,op_bias,vol_averse,dice_averse=tuple(new[i]+traits[player][i]-original[i] for i in range(5))
            phase_counts['early' if progress<.34 else 'middle' if progress<.67 else 'late'][policy]+=1
        mode_counts[player][policy]+=1;mode_turns[player]+=1
        future=future_w*(1-progress)**.75
        # Never read other players' actual holdings when choosing.
        rivals=estimates[player].copy(); rivals[player]=0
        val=values(pos,future,progress)-vol_averse*(1-progress)*VOL[np.arange(6),pos]
        # Primary rival gets more weight; other opponents still matter.
        rival_scores=rivals@val + bonus_value(rivals); weights=np.exp(np.clip((rival_scores-rival_scores.max())/(7 if policy=='defender' else 12),-30,0)); weights[player]=0
        weights/=weights.sum()
        rival_exposure=weights@rivals
        if policy=='black_hunter':val[4]+=1.6*(1-progress)
        build = 0.5 * (1 - progress)
        before_value = bonus_value(current, build)
        before_exact = bonus_value(current)
        portfolio_before=bias_value(policy,current,progress)
        base_obj=(current-rival_w*rival_exposure)@val+portfolio_before
        now_prices = TRACKS[np.arange(6),pos]
        other_scores = np.delete(rivals @ now_prices + bonus_value(rivals),player)
        top_estimate = other_scores.max()
        lead = int(current @ now_prices + before_exact - top_estimate)
        tied_rivals = int(np.count_nonzero(other_scores == top_estimate))
        last_card = action['acquire'] + 1 == acq_end
        card_forecasts = []
        # Acquisition, expected dice yield truncated by supply after printed rewards.
        card_scores=[]; wild_choice=[]
        for j,card in enumerate(market):
            fixed,d,w=CARDS[card]; gain=np.minimum(fixed,stock); dice=d+(bonus[j] if j<2 else 0)
            # Choose wildcard color before rolling dice. Black cannot be chosen, only rolled.
            choices=[-1] if not w else [k for k in (0,1,2,3,5) if stock[k]>gain[k]] or [-1]
            best=-1e100; choice=-1
            for k in choices:
                g=gain.copy()
                if k>=0:g[k]+=1
                rem=stock-g
                exp_gain=g+DICE_E[dice,np.minimum(rem,5)]
                face_val=np.where(rem>0,val,0.)
                score=exp_gain@val-dice_averse*math.sqrt(dice)*face_val.std()
                score+=bias_value(policy,current+exp_gain,progress)-portfolio_before
                if policy=='black_hunter':score+=.18*dice*(1-progress)
                score, end_chance, win_given_end = terminal_card_score(
                    score, lead, tied_rivals, rem, dice, g, exp_gain, val, now_prices, last_card, current, build, before_value, before_exact)
                if score > best:
                    best, choice = score, k
                    best_forecast = (end_chance, win_given_end)
            card_scores.append(best)
            wild_choice.append(choice)
            card_forecasts.append(best_forecast)
        # All legal market operations; no paying for zero movement at a track edge.
        newpos=np.clip(pos+MOVE,0,end)
        valid=(COST<=current).all(axis=1)&((~TARGS)|(newpos!=pos)).all(axis=1)
        if not two: valid &= SINGLE_MASK
        if guard:
            outward=(abs(newpos-center)>abs(pos-center))&(abs(newpos-center)>=center+1-guard)
            valid &= ((~outward)|MATCH).all(axis=1)
        idx=np.flatnonzero(valid)
        best_op=-1; op_score=-1e9
        # Small choice noise models imperfect play, not external random prices.
        if len(idx):
            pp=newpos[idx]
            now=TRACKS[np.arange(6),pp]
            fc=FUT[np.arange(6),pp]
            nv=(1-future)*now+future*(.70*fc+.30*np.maximum(now,FLOOR))+(1-progress)*.65
            nv-=vol_averse*(1-progress)*VOL[np.arange(6),pp]
            if policy=='black_hunter':nv[:,4]+=1.6*(1-progress)
            scores=((current-COST[idx]-rival_w*rival_exposure)*nv).sum(axis=1)-base_obj
            scores+=bias_value(policy,current-COST[idx],progress)
            scores+=bonus_value(current-COST[idx], build) - before_value
            scores+=op_bias*(1-progress*.5)
            # deterministic random tie-break plus modest uncertainty
            scores+=noise.uniform(-.15,.15,len(idx))
            ix=int(np.argmax(scores));best_op=int(idx[ix]);op_score=float(scores[ix])
        cs=np.array(card_scores)+noise.uniform(-.15,.15,len(market))
        card_idx=int(np.argmax(cs))
        if trace:
            end_chance, win_given_end = card_forecasts[card_idx]
            forecast = dict(card=market[card_idx], position=card_idx, wild=wild_choice[card_idx],
                            end_chance=end_chance, win_share_if_ended=win_given_end,
                            estimated_lead=lead)
        # track immediate leader change on the final move; actual hands used for metrics only
        if acq_end is not None or turn==(n*rounds-n if closing else n*rounds-1):
            s=hands@TRACKS[np.arange(6),pos]+bonus_value(hands); last_before=set(np.flatnonzero(s==s.max()))
        if closing and turn>=n*(rounds-1):
            if op_score>0:
                cost=COST[best_op]; pending+=MOVE[best_op]; stock+=cost; hands[player]-=cost
                change=-cost; returns+=int(cost.sum());paid+=cost;targets+=TARGS[best_op]
                action['manipulate']+=1;action['two_color']+=int(cost.sum()==2);player_ops[player]+=1
            else:
                change=np.zeros(6,int);action['pass']+=1
            if turn==n*rounds-1: pos=np.clip(pos+pending,0,end)
        elif op_score>cs[card_idx]:
            cost=COST[best_op]; op_details=[list(x) for x in OPS[best_op]] if trace else None; pos=newpos[best_op].copy(); stock+=cost; hands[player]-=cost
            change=-cost; returns+=int(cost.sum());paid+=cost;targets+=TARGS[best_op]
            action['manipulate']+=1;action['two_color']+=int(cost.sum()==2);player_ops[player]+=1
        else:
            j=card_idx; event_card=[int(market[j]),j] if trace else None; fixed,d,w=CARDS[market[j]];
            for loc,card in enumerate(market):offered_groups[card_kind(*CARDS[card])+':'+str(loc)]+=1
            chosen_groups[card_kind(fixed,d,w)+':'+str(j)]+=1
            pick_types['wild' if w else ('dice_only' if not fixed.sum() else ('mixed' if d else 'fixed'))]+=1; chosen_patterns[str((tuple(int(x) for x in fixed),int(d)))]+=1; gain=np.minimum(fixed,stock); missed+=int((fixed-gain).sum());stock-=gain
            if w:
                wild_taken+=1; k=wild_choice[j]
                if k>=0:
                    assert stock[k]>0 and k!=4
                    stock[k]-=1; gain[k]+=1; wild_colors[k]+=1
                else:missed+=1
            dice=d+(bonus[j] if j<2 else 0); dice_total+=dice
            for _ in range(dice):
                k=rng.randrange(6)
                if trace:roll_faces.append(k)
                if stock[k]>0: stock[k]-=1;gain[k]+=1
                else: missed+=1
            hands[player]+=gain; acquired+=gain; change=gain; goods+=int(gain.sum());picks[j]+=1
            zero_cards+=int(gain.sum()==0); action['acquire']+=1;player_acq[player]+=1;player_dice[player]+=dice
            market.pop(j)
            if cursor>=len(deck): raise RuntimeError('deck exhausted; shorten rounds or extend deck')
            market.append(deck[cursor]);cursor+=1
        # Own holdings exact; noisy memories of publicly visible gain/return events.
        for observer in range(n):
            if closing and turn>=n*(rounds-1): continue
            if observer==player: estimates[observer,player]=hands[player]
            elif rng.random()<memory: estimates[observer,player]=np.maximum(0,estimates[observer,player]+change)
        assert np.array_equal(stock+hands.sum(axis=0),supply) and (stock>=0).all()
        delta=TRACKS[np.arange(6),pos]-prev_prices
        price_changes+=delta!=0; abs_changes+=abs(delta); changed_turns+=int((delta!=0).any()); move_spaces+=abs(pos-prev_pos)
        paid_negative+=np.maximum(-change,0)*(prev_prices<0); paid_zero+=np.maximum(-change,0)*(prev_prices==0)
        peak_black=max(peak_black,int(TRACKS[4,pos[4]]))
        empty=stock==0;ever_empty|=empty;empty_turns+=empty
        ever_monopoly|=(hands==supply).any(axis=0)
        ever_edge|=(pos==0)|(pos==end);maxdist=np.maximum(maxdist,abs(pos-center))
        min_stock=min(min_stock,int(stock.sum()));fully_empty+=int(stock.sum()==0);low_stock_turns+=int(stock.sum()<=10)
        max_empty=max(max_empty,int(empty.sum()));max_ever=max(max_ever,int(ever_empty.sum()))
        if trigger is None:
            count=int((empty&end_mask).sum()) if mode=="simultaneous" else int((ever_empty&end_mask).sum())
            if (empty_end is not None and count>=empty_end and action["acquire"]>=min_acq) or (low_end is not None and stock.sum()<=low_end) or (near_end is not None and (stock<=1).sum()>=near_end):
                trigger="stock";trigger_turn=turn+1;trigger_acq=action["acquire"];trigger_colors=np.flatnonzero(empty&end_mask).tolist()
            elif acq_end is not None and action["acquire"]>=acq_end:
                trigger="cards";trigger_turn=turn+1;trigger_acq=action["acquire"]
            elif late_active and (empty[[0,1,2,3,5]]).any():
                trigger="late_stock";trigger_turn=turn+1;trigger_acq=action["acquire"]
            elif hard_active:
                trigger="round_cap";trigger_turn=turn+1;trigger_acq=action["acquire"]
        if trigger is not None and trigger_actor is None:
            trigger_actor=player
            if trace:trigger_state=dict(stock=stock.tolist(),positions=(pos+1).tolist(),hands=hands.tolist(),scores=(hands@TRACKS[np.arange(6),pos]+bonus_value(hands)).tolist())
            current_scores=hands@TRACKS[np.arange(6),pos]+bonus_value(hands)
            trigger_actor_leading=bool(current_scores[player]==current_scores.max())
        if trace:
            history.append(dict(best_card_forecast=forecast,turn=turn+1,round=rnum+1,player=player,policy=policy,card=event_card,rolls=roll_faces,operation=op_details,change=change.tolist(),stock=stock.tolist(),positions=(pos+1).tolist(),prices=TRACKS[np.arange(6),pos].tolist(),hands=hands.tolist(),scores=(hands@TRACKS[np.arange(6),pos]+bonus_value(hands)).tolist(),market=market.copy(),trigger=trigger,used_cards=action['acquire']))
        if trigger is not None:break
    else:
        if acq_end is not None:trigger="safety";trigger_turn=turn+1;trigger_acq=action["acquire"]
    before_final=hands@TRACKS[np.arange(6),pos]+bonus_value(hands)
    before_final_winners=set(np.flatnonzero(before_final==before_final.max()))
    final_ops=0
    if final_auction:
        # After the normal ending round all players secretly choose pass or one
        # legal single-color manipulation. Reveal together; sum moves and clamp once.
        # No player sees anyone else's choice before choosing.
        pending=np.zeros(6,int); paid_final=np.zeros_like(hands)
        val=TRACKS[np.arange(6),pos]
        newpos=np.clip(pos+MOVE,0,end)
        for i in range(n):
            _,rw,_,_,_=traits[i]
            rivals=estimates[i].copy();rivals[i]=0
            rs=rivals@val;w=np.exp(np.clip((rs-rs.max())/12,-30,0));w[i]=0;w/=w.sum()
            exposure=w@rivals
            idx=np.flatnonzero(SINGLE_MASK&(COST<=hands[i]).all(axis=1)&((~TARGS)|(newpos!=pos)).all(axis=1))
            if not len(idx):continue
            pp=newpos[idx];nv=TRACKS[np.arange(6),pp]
            gains=((hands[i]-COST[idx]-rw*exposure)*nv).sum(axis=1)-(hands[i]-rw*exposure)@val
            gains+=noise.uniform(-.15,.15,len(idx))
            j=idx[gains.argmax()]
            if gains.max()>0:
                pending+=MOVE[j];paid_final[i]=COST[j];final_ops+=1
                targets+=TARGS[j];paid+=COST[j];returns+=int(COST[j].sum())
        pos=np.clip(pos+pending,0,end);hands-=paid_final;stock+=paid_final.sum(axis=0)
        ever_edge|=(pos==0)|(pos==end)
        assert np.array_equal(stock+hands.sum(axis=0),supply)
    finalval=TRACKS[np.arange(6),pos];scores=hands@finalval+bonus_value(hands)
    winners=np.flatnonzero(scores==scores.max()); w=1/len(winners)
    last_changed=set(winners)!=last_before
    contrib=hands[winners]*finalval; dominant=np.zeros(6);
    for row in contrib:
        ix=np.flatnonzero(row==row.max());dominant[ix]+=1/(len(ix)*len(winners))
    without_black=scores-hands[:,4]*finalval[4]
    black_decisive=finalval[4]>0 and any(without_black[w]<without_black.max() for w in winners)
    return dict(adaptive_seats=sorted(adaptive),mode_counts=mode_counts,phase_counts=phase_counts,mode_switches=mode_switches.tolist(),last_before=sorted(last_before),market=market.copy(),history=history,trigger_state=trigger_state,trigger_actor=trigger_actor,trigger_actor_leading=trigger_actor_leading,final_hands=hands.copy(),trigger_colors=trigger_colors,wild_colors=wild_colors,wild_taken=wild_taken,offered_groups=offered_groups,chosen_groups=chosen_groups,pick_types=pick_types,chosen_patterns=chosen_patterns,price_changes=price_changes,abs_changes=abs_changes,paid_negative=paid_negative,paid_zero=paid_zero,peak_black=peak_black,changed_turns=changed_turns,move_spaces=move_spaces,black_decisive=black_decisive,final_ops=final_ops,final_auction_changed=set(winners)!=before_final_winners,final_player=player,black_holders=int((hands[:,4]>0).sum()),black_winner_owns=float((hands[winners,4]>0).mean()),black_winner_positive=float((contrib[:,4]>0).mean()),black_winner_negative=float((contrib[:,4]<0).mean()),player_acq=player_acq,player_ops=player_ops,player_dice=player_dice,trigger=trigger,trigger_turn=trigger_turn,trigger_acq=trigger_acq,max_empty=max_empty,max_ever=max_ever,acquired=acquired,paid=paid,targets=targets,dominant=dominant,turns=turn+1,action=action,picks=picks,empty_turns=empty_turns,ever_empty=ever_empty,ever_edge=ever_edge,ever_monopoly=ever_monopoly,missed=missed,dice_total=dice_total,goods=goods,returns=returns,zero_cards=zero_cards,fully_empty=fully_empty,min_stock=min_stock,low_stock_turns=low_stock_turns,final_stock=stock,maxdist=maxdist,final_pos=pos,final_val=finalval,scores=scores,winners=winners,win_weight=w,policies=policies,last_changed=last_changed,win_gems=hands[winners].mean(axis=0),win_contribution=(hands[winners]*finalval).mean(axis=0),last_win_before=int(n-1 in last_before))

def run(label,games,seed,**kw):
    rng=random.Random(seed); n=kw.get('n',4); rounds=kw.get('rounds',10); agg=Counter(); vec={}; seats=np.zeros(n); policy_games=Counter();policy_wins=Counter(); last_before=0; durations=[]
    for i in range(games):
        r=play(rng,**kw);agg.update(r['action']);durations.append(r['turns'])
        for k in ['missed','dice_total','goods','returns','zero_cards','fully_empty','min_stock','low_stock_turns','last_changed']:
            agg[k]+=r[k]
        agg['any_edge']+=int(r['ever_edge'][:5].any());agg['any_empty']+=int(r['ever_empty'].any())
        agg['tie']+=int(len(r['winners'])>1)
        agg['winner_score']+=r['scores'].max();agg['margin']+=np.sort(r['scores'])[-1]-np.sort(r['scores'])[-2]
        for k in ['acquired','paid','targets','dominant','picks','empty_turns','ever_empty','ever_edge','ever_monopoly','final_stock','maxdist','final_pos','final_val','win_gems','win_contribution']:
            vec[k]=vec.get(k,np.zeros_like(r[k],dtype=float))+r[k]
        for p in r['policies']:policy_games[p]+=1
        for j in r['winners']:
            seats[j]+=r['win_weight'];policy_wins[r['policies'][j]]+=r['win_weight']
        last_before+=r['last_win_before']
    acq=agg['acquire'];ops=agg['manipulate']; turns=sum(durations)
    result=dict(acquired=(vec['acquired']/games).tolist(),paid=(vec['paid']/games).tolist(),targets=(vec['targets']/games).tolist(),dominant_pct=(vec['dominant']/games*100).tolist(),label=label,games=games,players=n,rounds=rounds,acq_end=kw.get("acq_end"),mean_turns=turns/games,turns_p10_p50_p90=np.percentile(durations,[10,50,90]).tolist(),pass_pct=100*agg['pass']/turns,acquire_pct=100*acq/turns,manipulate_pct=100*ops/turns,two_color_pct_of_ops=100*agg['two_color']/max(1,ops),pick_pct=(vec['picks']/max(1,acq)*100).tolist(),any_edge_pct=100*agg['any_edge']/games,edge_pct=(100*vec['ever_edge']/games).tolist(),any_empty_pct=100*agg['any_empty']/games,empty_pct=(100*vec['ever_empty']/games).tolist(),empty_turn_pct=(100*vec['empty_turns']/turns).tolist(),monopoly_pct=(100*vec['ever_monopoly']/games).tolist(),fully_empty_turn_pct=100*agg['fully_empty']/turns,low_stock_turn_pct=100*agg['low_stock_turns']/turns,zero_acq_pct=100*agg['zero_cards']/max(1,acq),missed_per_game=agg['missed']/games,dice_per_game=agg['dice_total']/games,goods_per_game=agg['goods']/games,returns_per_game=agg['returns']/games,min_stock_mean=agg['min_stock']/games,final_stock=(vec['final_stock']/games).tolist(),maxdist=(vec['maxdist']/games).tolist(),final_pos=(vec['final_pos']/games+1).tolist(),final_price=(vec['final_val']/games).tolist(),winner_gems=(vec['win_gems']/games).tolist(),winner_contribution=(vec['win_contribution']/games).tolist(),seat_win_pct=(seats/games*100).tolist(),policy_win_pct={p:100*policy_wins[p]/policy_games[p] for p in policy_games},policy_games=dict(policy_games),last_move_changed_winner_pct=100*agg['last_changed']/games,last_seat_leading_before_last_move_pct=100*last_before/games,mean_winner_score=agg['winner_score']/games,mean_margin=agg['margin']/games,tie_pct=100*agg['tie']/games)
    print(label, 'acq',round(result['acquire_pct'],1),'edge',round(result['any_edge_pct'],1),'stock',np.round(result['final_stock'],1),'seat',np.round(result['seat_win_pct'],1),flush=True)
    return result


# Roles, not colors, are what change. K is dice-only; W is fixed 4 unless explicitly tested.
ROLES={
 "linear":[-15,-13,-11,-9,-7,-5,-3,-1,1,3,5,7,9,11,13,15,17],
 "stairs_old":[-20,-15,-10,-10,-5,-5,-5,0,0,0,5,5,15,15,15,25,25],
 "stairs_wide":[-30,-30,-30,-10,-10,-10,0,0,0,0,0,0,15,15,15,40,40],
 "stairs_mid":[-30,-30,-15,-15,-15,-5,-5,0,0,0,0,10,10,10,25,25,40],
 "stairs_tuned":[-35,-25,-25,-12,-12,-12,-4,-4,0,0,0,8,8,8,20,20,35],
 "stairs_access":[-35,-20,-20,-20,-8,-8,-8,0,0,0,8,8,8,20,20,20,35],
 "stairs_access2":[-40,-25,-25,-25,-10,-10,-10,0,0,0,10,10,10,25,25,25,40],
 "stairs_start3":[-35,-20,-20,-20,-8,-8,-8,0,0,0,0,10,10,10,22,22,35],
 "M":[-8,-4,0,3,7,9,6,4,2,4,6,9,7,3,0,-4,-8],
 "U":[13,8,5,3,2,1,1,0,0,0,1,1,2,3,5,8,13],
 "U_high":[21,13,8,5,3,2,1,0,0,0,1,2,3,5,8,13,21],
 "quadratic":[-35,-27,-20,-14,-9,-5,-2,0,1,2,4,7,11,16,22,29,37],
 "exponential":[-64,-36,-20,-12,-8,-5,-3,-1,0,1,3,5,8,12,20,36,64],
 "fixed1":[1]*17,
 "fixed4":[4]*17,
}
MID=[('RRR',0,3),('BBB',0,3),('GGG',0,1),('YYY',0,3),('GG',0,4),('YY',0,4),('WW',0,4),
 ('RBG',0,3),('RBY',0,3),('RBW',0,3),('GY',0,4),('RB',0,1),
 ('RR',1,4),('BB',1,2),('GG',1,1),('G',1,3),('Y',1,3),('W',1,3),('',2,6),('',3,2)]
# Move printed gems from strong M asset to blue or U as needed, preserving 60 cards and 114 printed gems.
def deck_variant(name):
    deck=[(g,d) for g,d,n in MID for _ in range(n)]
    if name=='mid':return deck
    # Three GG cards -> BB, one RRR -> YYY for a blue/fuel-rich deck.
    if name=='fuel':
        for _ in range(3):deck[deck.index(('GG',0))]=('BB',0)
        deck[deck.index(('RRR',0))]=('YYY',0)
    elif name=='diverse':
        for _ in range(2):deck[deck.index(('RRR',0))]=('RBY',0)
        for _ in range(2):deck[deck.index(('GG',0))]=('BY',0)
    elif name=='balanced':
        for _ in range(2):deck[deck.index(('GG',0))]=('BY',0)
        deck[deck.index(('RRR',0))]=('BBB',0)
    else:raise ValueError(name)
    return deck
STOCKS={
 "prior":[20,12,22,14,6,12],
 "fuel":[18,12,18,20,6,12],
 "fuel_more":[16,14,16,24,6,10],
 "green_less":[18,16,14,20,6,12],
 "rare_black":[18,14,18,20,4,12],
 "black8":[18,12,16,20,8,12],
 "less_total":[16,10,16,18,6,10],
 "compact76":[16,14,12,18,6,10],
 "compact70":[14,12,12,16,6,10],
}
def configure(mapping,deck,horizon=4):
    global TRACKS,FUT,CARDS,VOL
    TRACKS=np.array([ROLES[r] for r in mapping])
    FUT=np.zeros_like(TRACKS,dtype=float)
    VOL=np.zeros_like(TRACKS,dtype=float)
    # Discount future reachable positions with distance. Identical for all colors.
    for c in range(6):
        for p in range(17):
            a=np.arange(max(0,p-horizon),min(17,p+horizon+1))
            dist=abs(a-p); w=.65**dist
            now=TRACKS[c,p]; vals=TRACKS[c,a]
            upside=max(0, np.max((vals-now)*(.72**dist)))
            FUT[c,p]=.55*(vals@w/w.sum())+.45*(now+upside)
            VOL[c,p]=np.std(TRACKS[c,max(0,p-2):min(17,p+3)])
    CARDS=[(np.array([letters.count(c) for c in LETTERS]),d) for letters,d in deck_variant(deck)]
    assert len(CARDS)==60
    assert sum(int(g.sum()) for g,d in CARDS)==114 and sum(d for g,d in CARDS)==34

def roles(blue='stairs_mid',yellow='U',black='exponential'):
    return ['linear',blue,'M',yellow,black,'fixed4']

SUPPLY5={
'86':[18,16,14,20,6,12],
'76':[16,14,12,18,6,10],
'70':[14,12,12,16,6,10],
'60':[12,10,10,14,5,9],
'52':[10,9,9,12,4,8],
'52_fuel':[10,9,8,15,4,6],
'44':[9,7,7,12,3,6],
}


STOCK_BY_N={3:'52',4:'60',5:'76'}

ROLES['black_mid']=[-64,-43,-29,-20,-14,-9,-5,-2,0,2,5,9,14,20,29,43,64]
ROLES['black_high']=[-64,-47,-34,-25,-18,-12,-7,-3,0,3,7,12,18,25,34,47,64]
ROLES['black_up']=[-64,-36,-20,-12,-8,-5,-3,-1,0,2,5,9,14,20,29,43,64]
def experiment(case):
    n,order,black,extra,games,seed=case
    configure(roles('stairs_access2','U_high',black),'fuel',4)
    rng=random.Random(seed)
    supply=np.array(SUPPLY5[STOCK_BY_N[n]]);supply[4]+=extra
    arr=[play(rng,n=n,supply=supply,acq_end=5*n,empty_end=2,order=order.split("+")[0],final_auction="+" in order) for _ in range(games)]
    counts=Counter(r['trigger'] for r in arr)
    round_counts=np.array([r['turns']/n for r in arr])
    seats=np.mean([np.isin(np.arange(n),r['winners'])*r['win_weight'] for r in arr],axis=0)*100
    return dict(n=n,order=order,black=black,extra_black=extra,games=games,seed=seed,stock=supply.tolist(),
      rounds_mean=float(round_counts.mean()),rounds_p10_p50_p90=np.percentile(round_counts,[10,50,90]).tolist(),
      stock_end_pct=100*counts['stock']/games,safety=counts['safety'],
      edge_pct=100*float(np.mean([r['ever_edge'][:5].any() for r in arr])),
      black_edge_pct=100*float(np.mean([r['ever_edge'][4] for r in arr])),
      black_any_empty_pct=100*float(np.mean([r['ever_empty'][4] for r in arr])),
      black_holders_mean=float(np.mean([r['black_holders'] for r in arr])),
      black_winner_owns_pct=100*float(np.mean([r['black_winner_owns'] for r in arr])),
      black_winner_positive_pct=100*float(np.mean([r['black_winner_positive'] for r in arr])),
      black_winner_negative_pct=100*float(np.mean([r['black_winner_negative'] for r in arr])),
      black_price_mean=float(np.mean([r['final_val'][4] for r in arr])),
      black_manips_mean=float(np.mean([r['targets'][4] for r in arr])),
      op_pct=100*sum(r['action']['manipulate'] for r in arr)/sum(r['turns'] for r in arr),
      winner_points=np.mean([r['win_contribution'] for r in arr],axis=0).tolist(),
      dominant_pct=(100*np.mean([r['dominant'] for r in arr],axis=0)).tolist(),
      winner_gems=np.mean([r['win_gems'] for r in arr],axis=0).tolist(),
      seats=seats.tolist(),seat_spread=float(seats.max()-seats.min()),
      last_actor_win_pct=100*float(np.mean([(r['final_player'] in r['winners'])*r['win_weight'] for r in arr])),
      last_changed_pct=100*float(np.mean([r['last_changed'] for r in arr])),final_auction_ops=float(np.mean([r['final_ops'] for r in arr])),final_auction_changed_pct=100*float(np.mean([r['final_auction_changed'] for r in arr])))

NEW_DECK_SPECS={'no3_mix': [['RR', 0, 1], ['RB', 0, 1], ['BB', 0, 3], ['BY', 0, 1], ['GG', 0, 1], ['GY', 0, 4], ['YY', 0, 4], ['WW', 0, 2], ['RBG', 0, 3], ['RBY', 0, 5], ['RBW', 0, 4], ['RGY', 0, 5], ['BYW', 0, 2], ['G', 1, 3], ['Y', 1, 3], ['W', 1, 3], ['RR', 1, 1], ['RB', 1, 2], ['BB', 1, 1], ['BY', 1, 2], ['BW', 1, 1], ['', 2, 6], ['', 3, 2]], 'no3_allmix': [['RR', 0, 1], ['RB', 0, 1], ['BB', 0, 3], ['BY', 0, 1], ['GG', 0, 1], ['GY', 0, 4], ['YY', 0, 4], ['WW', 0, 2], ['RBG', 0, 4], ['RBY', 0, 5], ['RBW', 0, 5], ['RGY', 0, 3], ['BGY', 0, 1], ['BYW', 0, 1], ['G', 1, 3], ['Y', 1, 3], ['W', 1, 3], ['RB', 1, 2], ['RY', 1, 2], ['BY', 1, 2], ['BW', 1, 1], ['', 2, 6], ['', 3, 2]], 'yellow_exception': [['RR', 0, 1], ['RB', 0, 1], ['BB', 0, 3], ['BY', 0, 1], ['GG', 0, 1], ['GY', 0, 4], ['YY', 0, 4], ['WW', 0, 2], ['RBG', 0, 5], ['RBY', 0, 5], ['RBW', 0, 5], ['RGY', 0, 1], ['RGW', 0, 1], ['YYY', 0, 2], ['G', 1, 3], ['Y', 1, 3], ['W', 1, 3], ['RR', 1, 1], ['RB', 1, 2], ['BB', 1, 1], ['BY', 1, 2], ['GW', 1, 1], ['', 2, 6], ['', 3, 2]], 'no3_lower': [['RR', 0, 4], ['RB', 0, 1], ['BB', 0, 6], ['GG', 0, 2], ['GY', 0, 4], ['YY', 0, 7], ['WW', 0, 3], ['RBG', 0, 3], ['RBY', 0, 3], ['RBW', 0, 3], ['G', 1, 3], ['Y', 1, 3], ['W', 1, 3], ['RR', 1, 1], ['RG', 1, 1], ['RW', 1, 1], ['BB', 1, 1], ['BY', 1, 1], ['BW', 1, 1], ['GY', 1, 1], ['', 2, 6], ['', 3, 2]]}

def make_deck(name):
    deck=deck_variant('fuel')
    def replace(old, new, n=1):
        for _ in range(n):deck[deck.index(old)]=new
    if name in NEW_DECK_SPECS:deck=[(g,d) for g,d,n in NEW_DECK_SPECS[name] for _ in range(n)]
    elif name=='baseline':pass
    elif name=='mono':
        # Preserve slot strength and dice, distribute mixed-color fixed rewards among their existing colors.
        for old,colors in [('RBG','RBG'),('RBY','RBY'),('RBW','RBW')]:
            for c in colors:replace((old,0),(c*3,0))
        for c in 'GGYY':replace(('GY',0),(c*2,0))
        replace(('RB',0),('RR',0))
    elif name=='dice_rich':
        for old,new,n in [(('BBB',0),('BB',1),3),(('RRR',0),('RR',1),2),
           (('YYY',0),('YY',1),4),(('WW',0),('W',1),4),(('GY',0),('G',1),2),
           (('GY',0),('Y',1),2),(('RBG',0),('RB',1),3)]:replace(old,new,n)
    elif name=='dice_mid':
        for old,new,n in [(('RRR',0),('RR',1),2),(('BBB',0),('BB',1),3),
                          (('YYY',0),('YY',1),4),(('GG',0),('G',1),1)]:replace(old,new,n)
    elif name=='dice_light':
        # Turn 16 one-die rewards into fixed rewards, plus two of the six dice-2 cards.
        # Apply replacements from a snapshot to avoid accidentally converting twice.
        deck=[(g+g[0],0) if g and d==1 else (g,d) for g,d in deck]
        replace(('',2),('GY',0));replace(('',2),('BW',0))
    elif name=='spread':
        # Same card sizes, dice, and per-color total: swap repeated gem colors between cards.
        # Favor fixed cards with distinct colors, keep the same-color mixed cards.
        rows=[list(g) for g,d in deck]
        for i,(g,d) in enumerate(deck):
            if d or len(g)<2:continue
            for a in range(len(rows[i])):
                c=rows[i][a]
                if rows[i].count(c)<2:continue
                for j,(h,e) in enumerate(deck):
                    if j==i or e or len(h)<2:continue
                    candidates=[b for b,x in enumerate(rows[j]) if rows[j].count(x)>1 and x not in rows[i] and c not in rows[j]]
                    if candidates:
                        b=candidates[0]; rows[i][a],rows[j][b]=rows[j][b],rows[i][a];break
        deck=[(''.join(c for c in 'RBGYW' for _ in range(row.count(c))),d) for row,(_,d) in zip(rows,deck)]
    else:raise ValueError(name)
    assert len(deck)==60 and sum(len(g)+d for g,d in deck)==(138 if name=='no3_lower' else 148)
    assert all(d<=3 and 'K' not in g for g,d in deck)
    assert name=='no3_lower' or Counter(len(g)+d for g,d in deck)==Counter(len(g)+d for g,d in deck_variant('fuel'))
    return deck

def diverse_deck(name):
    if name=='old':return [(g,d,0) for g,d in make_deck('no3_lower')]
    colors='RBGYW'
    pairs=[''.join(t) for t in itertools.combinations(colors,2)]
    triples=[''.join(t) for t in itertools.combinations(colors,3)]
    deck=[(c*2,0,0) for c in colors]+[(c*2,0,0) for c in 'RBY']
    deck += [(g,0,0) for g in pairs]*2
    deck += [(c,1,0) for c in colors]*2
    deck += [('',2,0)]*2
    deck += [(g,0,0) for g in triples]
    deck += [(g,1,0) for g in pairs if g!='BG']
    deck += [('',3,0)]
    assert len(deck)==60
    if name in ('wild','wild_dice'):
        # Replace existing two-reward cards (not add reward). Choice before dice.
        for g in ['RB','BG','GY','YW','RW']:
            deck.remove((g,0,0))
            # Use each of the five possible fixed gems once.
        deck.extend((c,0,1) for c in colors)
        for c in 'RY':
            deck.remove((c,1,0));deck.append(('',1,1))
        if name=='wild_dice':
            for g,c in [('RBG','R'),('RBW','B'),('GYW','Y'),('BGW','G'),('RYW','W')]:
                deck.remove((g,0,0));deck.append((c,2,0))
    elif name!='diverse':raise ValueError(name)
    assert max(Counter(deck).values())<=2
    return deck

def deck_info(deck):
    c=Counter((''.join(x for x in LETTERS for _ in range(g.count(x))),d,w) for g,d,w in deck)
    return dict(types=len(c),specs=[dict(gems=g,dice=d,wild=w,count=k) for (g,d,w),k in sorted(c.items())],
                max_copies=max(c.values()),same2=sum(len(g)==2 and len(set(g))==1 and d==0 and w==0 for g,d,w in deck),
                printed_gems=[sum(g.count(x) for g,d,w in deck) for x in LETTERS],
                printed_dice=sum(d for g,d,w in deck),wild=sum(w for g,d,w in deck),
                two_reward=sum(len(g)+d+w==2 for g,d,w in deck))



GREENS={
 'far0':[-12,-6,0,5,9,6,3,1,0,1,3,6,9,5,0,-6,-12],
 'far1':[-12,-6,0,5,9,6,3,2,1,2,3,6,9,5,0,-6,-12],
}
ENDINGS={'fixed30':(0,30,0),'fixed30cap':(0,30,12),'fixed24cap':(0,24,12),'scaled5cap':(5,0,12)}
def deck40():
    colors='RBGYW'
    deck=[(c*2,0,0) for c in colors]
    deck += [(''.join(t),0,0) for t in itertools.combinations(colors,2)]
    deck += [(c,1,0) for c in colors]
    deck += [(c,0,1) for c in colors]+[('',1,1),('',2,0)]
    deck += [(g,0,0) for g in ('RBG','RBY','RBW','RGY','BGW','GYW')]
    deck += [(g,1,0) for g in ('RY','RW','BY','BW','GY','GW')]
    deck += [('',3,0)]
    assert len(deck)==40 and len(set(deck))==40
    assert [sum(g.count(c) for g,d,w in deck) for c in colors]==[14]*5
    assert sum(d for g,d,w in deck)==17 and sum(w for g,d,w in deck)==6
    return deck
def setup(green,deck_name):
    global CARDS
    ROLES['white_test']=[2]*17
    ROLES['green_test']=GREENS[green]
    configure(['linear','stairs_access2','green_test','U_high','black_up','white_test'],'fuel',4)
    deck=deck40() if deck_name=='40' else diverse_deck('wild')
    CARDS=[(np.array([g.count(c) for c in LETTERS]),d,w) for g,d,w in deck]
def compare(case):
    n,green,ending,deck_name,label,lineup,games,seed=case
    setup(green,deck_name)
    mult,fixed,cap=ENDINGS[ending]
    limit=fixed or math.ceil(mult*n)
    late=0
    supply=np.array(SUPPLY5[STOCK_BY_N[n]])
    arr=[play(random.Random(seed+i),n=n,supply=supply,acq_end=limit,empty_end=2,order='rotate',lineup=lineup,late_round=late,hard_round=cap) for i in range(games)]
    turns=sum(r['turns'] for r in arr); ops=sum(r['action']['manipulate'] for r in arr); acq=sum(r['action']['acquire'] for r in arr)
    rounds=np.array([r['turns']/n for r in arr])
    def avg(k):return np.mean([r[k] for r in arr],axis=0)
    def pct(xs):return 100*float(np.mean(xs))
    def vec(k):return avg(k).tolist()
    stats={p:Counter() for p in POLICIES}
    for r in arr:
        for i,p in enumerate(r['policies']):
            a=stats[p];a['games']+=1;a['wins']+=(r['win_weight'] if i in r['winners'] else 0)
    return dict(n=n,green=green,ending=ending,deck=deck_name,label=label,lineup=lineup,games=games,seed=seed,limit=limit,rounds=float(rounds.mean()),rounds_p10_p50_p90=np.percentile(rounds,[10,50,90]).tolist(),
        short_pct=pct(rounds<=5),long_pct=pct(rounds>=13),max_rounds=int(rounds.max()),
        manipulation_pct=100*ops/turns,actual_changes=vec('price_changes'),
        trigger_pct={k:100*v/games for k,v in Counter(r['trigger'] for r in arr).items()}, stock_end_pct=pct([r['trigger'] in ('stock','late_stock') for r in arr]),safety=sum(r['trigger']=='safety' for r in arr),
        edge_pct=pct([r['ever_edge'][:5].any() for r in arr]),edge_color_pct=(100*avg('ever_edge')).tolist(),
        black64_pct=pct([r['peak_black']==64 for r in arr]),black20_pct=pct([r['peak_black']>=20 for r in arr]),
        black_decisive_pct=pct([r['black_decisive'] for r in arr]),winner_points=vec('win_contribution'),largest_color_pct=(100*avg('dominant')).tolist(),winner_score=float(np.mean([r['scores'].max() for r in arr])),
        acquired=vec('acquired'),paid=vec('paid'),final_stock=vec('final_stock'),dice_per_game=float(avg('dice_total')),
        wild_colors=vec('wild_colors'),wild_pick_pct=100*sum(r['wild_taken'] for r in arr)/acq,last_changed_pct=pct([r['last_changed'] for r in arr]),
        last_actor_win_pct=pct([(r['final_player'] in r['winners'])*r['win_weight'] for r in arr]),
        seats=(100*np.mean([np.isin(np.arange(n),r['winners'])*r['win_weight'] for r in arr],axis=0)).tolist(),
        stats={p:dict(a) for p,a in stats.items() if a['games']})

ENDINGS.update({'scaled4cap':(4,0,12),'scaled6cap':(6,0,12),'scaled5':(5,0,0),'scaled4':(4,0,0)})
def compact(r,n,seed):
    return dict(adaptive_seats=r["adaptive_seats"],mode_counts=r["mode_counts"],phase_counts=r["phase_counts"],mode_switches=r["mode_switches"],last_before=r["last_before"],last_player=r["final_player"],players=n,seed=seed,rounds=(r['turns']+n-1)//n,turns=r['turns'],trigger=r['trigger'],trigger_turn=r['trigger_turn'],trigger_acq=r['trigger_acq'],trigger_colors=r['trigger_colors'],trigger_actor=r['trigger_actor'],final_cards=r['market'],stock=r['final_stock'].tolist(),positions=(r['final_pos']+1).tolist(),prices=r['final_val'].tolist(),hands=r['final_hands'].tolist(),scores=r['scores'].tolist(),contributions=(r['final_hands']*r['final_val']).tolist(),winners=r['winners'].tolist(),policies=r['policies'],acquisitions=r['player_acq'].tolist(),operations=r['player_ops'].tolist(),dice=r['player_dice'].tolist(),peak_black=r['peak_black'],black_decisive=bool(r['black_decisive']),last_changed=bool(r['last_changed']),history=r['history'],trigger_state=r['trigger_state'])

original_setup = setup
def setup(green, deck_name):
    global CARDS
    original_setup(green,deck_name)
    TRACKS[3,:] = 1
    TRACKS[5,:] = 0
    FUT[3,:] = 1
    FUT[5,:] = 0
    VOL[3,:] = 0
    VOL[5,:] = 0
    CARDS = [(v[[0,1,2,5,4,3]],d,w) for v,d,w in CARDS]
