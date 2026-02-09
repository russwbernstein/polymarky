%sql

with b as 
(select distinct  market_id, current_price buy_price, timestamp buy_time 
from opportunities
where action='BUY'
)
,
s as 
(select distinct market_id, current_price sell_price, timestamp  sell_time
from opportunities
where action='SELL')
, c as 
(
select distinct b.market_id,buy_price,buy_time,sell_price, sell_price/buy_price as inc
 from b 
 join s on s.market_id=b.market_id and s.sell_time>b.buy_time and sell_price>(buy_price*1.5)
)

select distinct c.market_id, max(inc) inc, sell_time,buy_time
from c
join s on s.market_id=c.market_id and c.inc=s.sell_price
group by c.market_id
-- select * from c
select count(distinct market_id) cnt, sum(inc)
from 
(select distinct market_id, max(inc) inc
from c
group by market_id
 );



 with b as
(select market_id, current_price, timestamp
from opportunities
where action='BUY'
)
,
s as
(select market_id, current_price, timestamp
from opportunities
where action='SELL')

select * from b
join s on s.market_id=b.market_id and s.current_price>(b.current_price*2);

select  count(distinct market_id) from opportunities where high_potential<>0