# Toronto Bike Share forecasting

Forecasts of bike pick-ups and drop-offs at each Bike Share Toronto station, for riders (where to
get or leave a bike) and for the people who move bikes between stations.

## Flow

**Departure**:
A bike taken out of a **station** by a rider.
_Avoid_: trip start, rental, ride

**Arrival**:
A bike returned to a **station** by a rider.
_Avoid_: trip end, return, drop-off (in data talk)

**Estimated flow**:
**Departures** and **arrivals** counted from minute-by-minute bike and dock counts rather than from
trip records, which the City publishes months late.
_Avoid_: actuals, ground truth

## Availability

**Chance of a bike**:
The probability that a **station** has at least one bike at a given minute ahead, from its bikes now
and the expected **departures** and **arrivals**.
_Avoid_: availability score, confidence

**Chance of a dock**:
The probability that a **station** has at least one free dock at a given minute ahead.

## Operations

**Rebalancing**:
Moving bikes by truck from stations that are filling up to stations that are emptying.
_Avoid_: redistribution, restocking

**Needs bikes**:
A **station** expected to turn riders away at pick-up within the next hour.
_Avoid_: at risk, low stock, empty station (it may not be empty yet)

**Needs space**:
A **station** expected to turn riders away at drop-off within the next hour.
_Avoid_: full station, overflow

**Riders turned away**:
The expected number of riders in the next hour who reach a **station** and find no bike (at
pick-up) or no free dock (at drop-off). The ranking order for **needs bikes** and **needs space**.
_Avoid_: missed rides, lost demand, unmet demand

**Bring**:
The number of bikes to add now so a **station** keeps a 90% **chance of a bike** for the whole
next hour.
_Avoid_: top up, restock target

**Clear**:
The number of bikes to take away now so a **station** keeps a 90% **chance of a dock** for the
whole next hour.
_Avoid_: remove, unload target

## Trust

**Track record**:
The live forecasts of past hours scored against the **estimated flow** for those hours.
_Avoid_: performance, accuracy history

**Same hour last week**:
The reference forecast: a **station**'s **departures** in the same hour seven days earlier. The model
has to beat it.
_Avoid_: weekly naive, lag baseline

**Launch bar**:
The three checks the **track record** must pass for two weeks before a public launch: beat **same
hour last week**, daily totals within 10% of the **estimated flow**, and stated chances that come
true as often as stated.
_Avoid_: KPI, acceptance criteria

**Warm-up**:
The first week of polling, before every **station** has a **same hour last week** value.
