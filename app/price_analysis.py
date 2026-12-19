"""Deterministic indicators and small statistical baselines on stored real bars."""
from datetime import date, timedelta
import math
from statistics import fmean, stdev


def sma(values, window):
    return [None if i+1<window else fmean(values[i+1-window:i+1]) for i in range(len(values))]


def ema(values, window):
    out=[None]*len(values)
    if len(values)<window:return out
    out[window-1]=fmean(values[:window]);alpha=2/(window+1)
    for i in range(window,len(values)):out[i]=alpha*values[i]+(1-alpha)*out[i-1]
    return out


def indicators(bars):
    close=[b['close'] for b in bars];n=len(close)
    avgs={w:sma(close,w) for w in (5,20,50,60,200)}
    fast,slow=ema(close,12),ema(close,26)
    macd=[None if slow[i] is None else fast[i]-slow[i] for i in range(n)]
    signal=[None]*25+ema(macd[25:],9) if n>=26 else [None]*n
    rsi=[None]*n
    if n>14:
        differences=[b-a for a,b in zip(close,close[1:])]
        gain=fmean(max(x,0) for x in differences[:14]);loss=fmean(max(-x,0) for x in differences[:14])
        for i in range(14,n):
            if i>14:
                gain=(13*gain+max(differences[i-1],0))/14
                loss=(13*loss+max(-differences[i-1],0))/14
            rsi[i]=50. if gain==loss==0 else 100. if loss==0 else 100-100/(1+gain/loss)
    result=[]
    for i,bar in enumerate(bars):
        mid=avgs[20][i]
        sigma=math.sqrt(fmean((x-mid)**2 for x in close[i-19:i+1])) if mid is not None else None
        result.append({**bar,**{'ma'+str(w):v[i] for w,v in avgs.items()},
            'bb_mid':mid,'bb_upper':mid+2*sigma if sigma is not None else None,
            'bb_lower':mid-2*sigma if sigma is not None else None,'rsi':rsi[i],
            'macd':macd[i],'macd_signal':signal[i],
            'macd_hist':macd[i]-signal[i] if signal[i] is not None else None})
    return result


def trading_signal(point):
    details=[]
    def add(state,description):details.append({'signal':state,'description':description})
    r=point['rsi']
    add('buy' if r<30 else 'sell' if r>70 else 'hold',f'RSI(14) {r:.1f}: 30 미만/70 초과 기준')
    hist=point['macd_hist']
    add('buy' if hist>0 else 'sell' if hist<0 else 'hold','MACD(12,26,9) 히스토그램 부호')
    up=point['ma5']>point['ma20']>point['ma60'];down=point['ma5']<point['ma20']<point['ma60']
    add('buy' if up else 'sell' if down else 'hold','5·20·60일 이동평균 정배열/역배열')
    add('buy' if point['close']<point['bb_lower'] else 'sell' if point['close']>point['bb_upper'] else 'hold',
        '20일 볼린저 밴드 ±2σ 이탈(평균회귀 규칙)')
    buys=sum(x['signal']=='buy' for x in details);sells=sum(x['signal']=='sell' for x in details)
    overall='buy' if buys>=2 and buys>sells else 'sell' if sells>=2 and sells>buys else 'hold'
    return {'overall':overall,'buy_count':buys,'sell_count':sells,'details':details}


def predict(prices, horizon, model):
    if len(prices)<253 or not all(math.isfinite(p) and p>0 for p in prices):
        raise ValueError('253 finite positive prices required')
    returns=[math.log(b/a) for a,b in zip(prices[-253:-1],prices[-252:])]
    mu=fmean(returns);sigma=stdev(returns)
    if model=='arima':
        x,y=returns[:-1],returns[1:];mx,my=fmean(x),fmean(y)
        variance=sum((v-mx)**2 for v in x)
        phi=max(-.98,min(.98,sum((a-mx)*(b-my) for a,b in zip(x,y))/variance)) if variance else 0.
        intercept=my-phi*mx
        residual=[b-intercept-phi*a for a,b in zip(x,y)]
        sigma=math.sqrt(sum(v*v for v in residual)/(len(residual)-2))
    elif model=='drift':phi,intercept=0.,mu
    else:raise ValueError('Unsupported forecast model')
    point=math.log(prices[-1]);previous=returns[-1];out=[]
    cumulative_variance=0.
    for h in range(1,horizon+1):
        previous=intercept+phi*previous;point+=previous
        response=sum(phi**j for j in range(h)) if model=='arima' else 1.
        cumulative_variance+=sigma*sigma*response*response
        spread=1.959963984540054*math.sqrt(cumulative_variance)
        # Stable serialization, without silently turning overflow into fake prices.
        values=[math.exp(v) for v in (point,point-spread,point+spread)]
        if not all(math.isfinite(v) and v>0 for v in values):raise ValueError('Unstable model output')
        out.append(dict(yhat=values[0],yhat_lower=values[1],yhat_upper=values[2]))
    return out


def backcheck(prices, model):
    start=max(253,len(prices)-60);errors=[];absolute=[]
    for i in range(start,len(prices)):
        y=predict(prices[:i],1,model)[0]['yhat']
        absolute.append(abs(y-prices[i]));errors.append(abs(y/prices[i]-1)*100)
    return {'sessions':len(errors),'mapePercent':fmean(errors) if errors else None,
            'maeDollar':fmean(absolute) if absolute else None,
            'method':'recent rolling 1-session checks; no independent holdout or profitability claim'}


def forecast(ticker,bars,days,model='both'):
    import pandas_market_calendars as mcal
    last=date.fromisoformat(bars[-1]['date'])
    dates=mcal.get_calendar('NASDAQ').schedule(start_date=last+timedelta(days=1),end_date=last+timedelta(days=90)).index[:days]
    if len(dates)!=days:raise ValueError('Incomplete forecast calendar')
    prices=[b['close'] for b in bars]
    models=[]
    for key in ('drift','arima') if model=='both' else (model,):
        values=predict(prices,days,key)
        models.append({'ticker':ticker,'model':key,'label':'Drift' if key=='drift' else 'ARIMA(1,1,0)',
            'forecast':[{'date':d.date().isoformat(),**v} for d,v in zip(dates,values)],
            'validation':backcheck(prices,key)})
    return {'lastPrice':prices[-1],'lastDate':bars[-1]['date'],'models':models,
        **{m['model']:m for m in models},'trainingSessions':252,
        'priceType':'provider_adjusted_rebased_to_last_close',
        'message':'실제 저장된 일봉으로 계산한 통계 예측입니다. 구간은 정규오차 가정 기반 95% 예측범위이며 보정 검증 전입니다. 정확도·수익을 보장하지 않습니다.'}
