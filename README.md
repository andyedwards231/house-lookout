# House Lookout

A house dashboard and home security for Home Assistant, in one sidebar page.

- **House pages** for a wall tablet, phone or computer: Home, Rooms, Energy and water, and a Family map.
- **Lookout** watches your cameras, doors, car and rooms. It ignores people walking past, tells you when someone stays, and only sounds sirens when more than one thing says someone is inside.

A tablet on the wall shows the house pages by day and Lookout at night. You choose every device yourself. Nothing is chosen for you, and nothing leaves your home unless you turn on the optional AI picture check.

Needs Home Assistant 2026.10 or later.

> House Lookout is not a certified alarm. It depends on Home Assistant, your network, your power and your devices, and it never calls anyone for help. In an emergency, ring the emergency services yourself.

## Install

1. In Home Assistant 2026.11 or later, go to **Settings > Marketplace > Add from link** and enter `https://github.com/andyedwards231/house-lookout`. Then install **House Lookout**.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and choose **House Lookout**.

**Lookout** then appears in the sidebar for everyone. Updates appear under **Settings > Updates** and need a restart. Open tablets load the new page by themselves.

To install by hand instead, copy the `custom_components/house_lookout` folder into the `custom_components` folder in Home Assistant's configuration folder. To update, replace the folder and restart.

### If you use Wall Panel

House Lookout does everything Wall Panel does, and copies its layout once, when you first add it.

1. **Keep Wall Panel until this is done.** Deleting Wall Panel also deletes its layout.
2. Add House Lookout and open **Lookout**. Check that the Home, Rooms, Energy and water, and Family map pages look the same as before.
3. Change each tablet's Start URL from `/wall-panel` to `/house-lookout`.
4. When you're happy, delete Wall Panel in **Settings > Devices & services**.

Not copied? If the house pages are empty, make sure Wall Panel is still there, then delete House Lookout and add it again **before** you set up security, because deleting it deletes its settings too.

## Set up security

Open **Lookout** and choose **Set up Lookout**. Only administrators can. There are five steps, and you can stop and carry on later.

1. **Areas.** Add each place to watch and say what kind it is. The kind decides how it reacts.

   | Kind | For | What it does |
   | --- | --- | --- |
   | Front | A driveway, path or porch people may walk past | Tells you only when someone stays |
   | Private outside | A back garden or side passage | The same as Front. To hear sooner, give this area its own shorter times |
   | Car | A car at home | Tells you straight away if it's opened |
   | Way in | A door or window with a sensor | Gives you time to enter your code |
   | Inside | A room with a movement or presence sensor | Can help confirm a break-in |

   For a room with a camera, also choose the **lights that can set off the camera** if automations switch any. Then a light going off by itself isn't taken for movement.

2. **Alerts and sirens.** Choose the sirens for a break-in, the speakers that talk at night and the phones to tell. A speaker can play a siren sound. Press **Test quietly** next to each one.
3. **Night and Away.** Say who lives here and what tracks them: a person, a phone, or another tracker such as Life360. Choose when Night and Away come on, and set a code.
   - **What shows it's you at night?** Add a movement sensor on the landing or in a bedroom if you have one. Without one, Lookout can't tell you from a burglar at night, so movement downstairs only counts after a door has opened.
4. **How careful.** Keep **Two signs** and, if you have a pet or a robot vacuum, say **Yes**.
5. **Check.** Lookout looks for anything missing, then starts **practice** for 14 days. You get every alert, but no siren sounds by itself.

At the end of practice Lookout tells you, and sirens can sound from then on. Look through the history first. If you would have been woken for nothing, change **How careful** or practise for longer.

## What happens

### Someone outside, at Night or Away

| When | What you get |
| --- | --- |
| Straight away | The light comes on after dark and a picture is saved. Nobody is disturbed |
| They stay 30 seconds | A notification with the picture. At night, a speaker says it quietly |
| They stay 2 minutes | An urgent alert that gets past silent mode, and the lights flash |

Outside sirens never sound by themselves. If you allow it for an area, hold **Hold for siren** to sound one for up to a minute. **It's fine** stops alerts from outside for 10 minutes. **I'm going outside** does the same before you go out at night.

You can change both times. When only movement was sensed, not a person, Lookout waits twice as long.

### A door opens

Lookout asks for your code on tablets, phones and speakers. If nobody enters it:

- and something also moved inside, it's a **possible break-in** and the sirens sound
- and nothing moved, you get an urgent alert and no siren

At night, if someone was moving around downstairs just before the door opened, it's treated as one of you going out. You get a quiet message and nobody has to enter a code.

### Movement inside

One sensor on its own never sounds a siren. You get an alert. Two different sensors first give a 30 second warning, out loud, so you can say it's you. Movement upstairs first means someone got out of bed, so it isn't treated as a break-in.

### Sirens

They stop after 3 minutes, or sooner if you enter the code, and never start again for the same event. Lookout then asks if everything is OK. **No** sounds them again.

### In each mode

| | Outside | Doors | Inside |
| --- | --- | --- | --- |
| **Off** | History only | History only | History only |
| **Night** | Alerts and speakers | Time to enter the code | Watched, but knows about people getting up |
| **Away** | Alerts | Time to enter the code | Watched after 2 minutes, so you can leave |

## Who can do what

- **Everyone signed in** can see Lookout, turn it on, press **It's fine** and hold for a siren.
- **Turning it off, or stopping an alarm,** needs the code, except for administrators on their own phone or computer.
- **A wall tablet's account always needs the code,** because anyone can touch it. Give each tablet its own account and choose it under **Settings > Wall tablets**.
- Five wrong codes in a row mean a wait, which gets longer.

## On the Home page

Press the pencil to change what it shows.

- **Household > Show people as:** a tile each, or a family clock. A tile says where someone is and since when, their speed and distance if they're driving, or the street they're on if they're out. A battery shows at 20% or less. Anyone who can see the screen can read this. Tap someone to open the family map where they are.
- **Status row > Turn the rate green below, and red above:** choose either or both. The price charts use the same colours.
- **Status row > Tap the parcel box to turn this on or off:** choose a toggle helper, such as one for "parcel in box". Leave it empty and the block does nothing.

## The Rooms page

A room with a temperature or humidity sensor shows the last 24 hours beside each number. Touch a chart, or slide along it, to see what it was at that time. There is nothing to set up: it uses the history Home Assistant already keeps.

## The Energy and water page

It shows what electricity, gas and water have cost today and on each of the last 14 days, where the electricity went, what is using power now, and when the price next changes. Press the pencil, then **Energy** or **Water**, to choose:

- **Cost and use today:** sensors that start again each day, such as the ones from your energy supplier's integration.
- **What's using electricity:** add each thing with a power sensor and give it a name. The biggest come first, and whatever no sensor covers shows as "Not measured". If two sensors read the same plug, add only one.
- **Price of a cubic metre of water:** add the sewerage price to it if you pay that. Until you set it, water shows how much was used, not what it cost.

Past days come from Home Assistant's own long-term statistics, so a sensor needs a **state class** to have them. A day without a record shows a dash, not zero. Each device's cost is worked out from its average power each hour and the price at the time, so it's close rather than exact.

## Set up a tablet

1. Sign in on the tablet with its own account, which should not be an administrator.
2. Set the Start URL to your Home Assistant address followed by `/house-lookout`.
3. Press the pencil at the top of the Home page and choose **Wall tablets**. Everything for tablets is there. Add the tablet and its account.
4. **Screen:** choose its screen switch. Lookout turns it on for urgent alerts, anything it says aloud, and cameras that come up. You can also add movement sensors that turn it on, and choose how long it stays on once nobody is there. It never turns off during an alarm.
5. **Battery and charger:** choose the battery sensor and the smart plug it charges from. Charging starts at 20% and stops at 85% unless you change them. If the battery stops answering for 10 minutes, the tablet may be flat, so it's charged for up to 4 hours. You're warned at 20%, or 5% below where charging starts.
6. **Doorbell and other cameras:** choose what to wait for, such as a doorbell, a person sensor or a motion sensor, and a camera. Add each sensor separately. Motion can go off often, so a person sensor is usually better. Every wall tablet shows that camera for 15 seconds to 2 minutes, then goes back. An alarm always comes first.
7. **Go back to the first page:** how long a tablet can be left on another page. It starts at 2 minutes. Touching the screen starts the time again, and it waits while someone is editing, entering a code or dealing with an alarm.
8. **Show Lookout at night:** choose **While Night is on** or **Between set times**. Set times only change the page. They don't turn Night on, so nothing is guarded by them.
9. **Home Assistant's sidebar:** hide it on wall tablets and for anyone who isn't an administrator. Lookout's menu button still opens it, so this tidies the page and doesn't stop anyone going elsewhere.

If an automation already turns the tablet's screen or charger on and off, disable it before choosing them here, so the two don't compete.

## For your own automations

| Entity | What it says |
| --- | --- |
| `alarm_control_panel` House Lookout | Off, Night, Away, waiting for the code or sounding. Turning off needs the code |
| Status and Reason | How serious it is, and the words at the top of the page |
| Someone outside | Whether anyone is outside now, in every mode |
| Latest alert | Every alert, with its title, message and area |
| Needs attention | Whether a device has stopped answering |
| Practice | Whether Lookout is practising |
| Test everything quietly | Tests all that can be made quiet, while Lookout is Off |

Setup can also run one of your own scripts at each step.

## Good to know

These are choices made to avoid false alarms. Each one means something is missed or later.

- At night, a door broken open while someone upstairs is awake gets a 30 second warning before the sirens.
- At night, a door that opens within a minute of someone being downstairs is a quiet message, not a countdown.
- When someone has gone out at night, the same door opening again within 10 minutes is taken to be them coming back.
- With **pets** on, movement alone never sounds a siren. A camera or sensor that recognises people has to see someone, on two devices, or a door has to open.
- A camera indoors can take lights going on or off for movement. If you choose those lights in its area, camera movement in the 15 seconds after Home Assistant switches one only goes in the history, unless it's still going when they're up. A person, any other sensor, or movement after a door opens counts at once. So do lights switched at the wall, because someone is standing there. If a camera is all that notices someone, and can't tell it's a person, you hear up to 15 seconds later.
- A door that keeps opening by itself, in the wind perhaps, gives one urgent alert and then a quiet message. For the next 4 hours you only hear about it if it stands open for 5 minutes or something moves inside. Sirens then come after a countdown, and at night a warning too.
- If someone sits still downstairs for 10 minutes after another person has gone up, getting up can give the spoken 30 second warning. Say it's you, or add a presence sensor to that room.
- If the last person's phone leaves while Night is on, Night stays on until morning. Then Away takes over, if nothing has moved indoors. If something has, Lookout turns off and tells you that everyone is out.
- With no sensor upstairs, someone who gets in at night without opening a door you've chosen is only in the history.
- Alerts for iPhones and Android phones need the Home Assistant app, signed in. Home Assistant can't always tell if a phone never got one, so choose more than one phone.
- If Home Assistant restarts during an alarm, sirens stop and stay off, and you get an urgent alert. Night and Away carry on.
- Lights that Lookout turned on just before a restart stay on.

## If something is wrong

Lookout says so on its page, and tells the phones when a device has stopped answering for 3 minutes. A device that has been gone for an hour, or anything that stops Lookout from guarding, is also in **Settings > Repairs**. **Settings > Devices & services > House Lookout > Download diagnostics** has only counts and choices, with no names, places or pictures.

## Go back

Disable House Lookout in **Settings > Devices & services** to stop it and keep everything you chose.

To remove it, delete it there, delete the `house_lookout` folder and restart. **Deleting it deletes its settings, history and pictures.** If you still have Wall Panel, set the tablets' Start URL back to `/wall-panel`.

## Preview and tests

Run these in this folder. The previews use pretend homes and connect to nothing.

```sh
python3 -m http.server 8765 --bind 127.0.0.1   # then open http://127.0.0.1:8765/preview/
node --test tests/*.test.mjs
python -m pytest                               # after: pip install -r requirements-test.txt
python package.py                              # makes the zip in dist/
```

How it works inside is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
