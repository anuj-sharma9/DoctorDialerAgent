

## Twilio Voice Agent
Purpose: to automate calling clinics and offices for retrieving and storing data on whether new patients are being accepted<br>
Tech stack: Python, Twilio for call-handling, Deepgram for voice AI API, Django for UI
Streams Twilio call audio to Deepgram STS and drives an AI receptionist caller.

### Install dependencies

```
python -m pip install -e .
```

### Environment variables

Create a `.env` file in the project root with the following keys:

```
DEEPGRAM_API_KEY=dg_xxx
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_FROM_NUMBER=+1XXXXXXXXXX
TWILIO_TWIML_URL=https://your-domain.example.com/twilio/voice
```

- `DEEPGRAM_API_KEY` already powers the `main.py` STS connection.
- `TWILIO_*` credentials allow the outbound dialer to place calls using the existing TwiML stream URL that invokes `main.py`.

### Ngrok setup

- Sign up or log in at [ngrok.com](https://dashboard.ngrok.com/) and install the CLI (`brew install ngrok/ngrok/ngrok` or download from the site).
- Grab your authtoken from the ngrok dashboard and run `ngrok config add-authtoken <TOKEN>` so ngrok can open tunnels under your account.
- Start a tunnel against the local agent server with `ngrok http 8000`. Copy the generated HTTPS/WSS URL; this is what you paste into your TwiML stream (`wss://<subdomain>.ngrok.io/twilio`) so Twilio can reach your `main.py` instance.
- Keep the ngrok terminal open while testing—if you restart it, update the URL in Twilio (unless you’re on a paid plan with reserved domains).


### Twilio Setup
- Go on Twilio and create an account if not already done.
- Once your account is created, go ahead and purchase a phone number with voice capability, preferably one with an area code associated with any location within the US (+1). 
- The free trial account should allow you to buy one number, however you can only make inbound and outbound calls with verified phone numbers. 
- (FREE ACCOUNTS) To add verified phone numbers, go on the search bar and type 'verified caller id' and click on that option, and there you can add any phone number but you must be able to verify it (e.g. via SMS). 
- Next populate the .env variables from the Twilio website, the account SID, auth token, and phone number that you bought, you can find this information in the main account dashboard page, make sure to format the number with +1 at the beginning, ALSO do not populate the twiml url variable just yet. 
- Next go the the search bar and type 'create twiml bin', this is how we set up the websocket to get deepgram api connected with twilio
    - You will then end up on the configuration page where you can enter any friendly name you like for example 'voice-agent', and a TwiML. 
    - For the TwiML, copy and paste the following:

```xml
<?xml version="1.0" encoding="UTF-8"?>

<Response>
    <Say language="en">"This call may be monitored or recorded, stand by."</Say>
    <Connect>
        <Stream url="wss://YOUR-NGROK-URL-GOES-HERE/twilio" />
    </Connect>
</Response>
```
    where you replace the url with your ngrok url while keeping the 'wss://' instead of 'https://' AND add the '/twilio' at the end.
    You can choose to remove the <Say> line, but it is usually good practice to keep it.
- Next go to the sidebar and click on active numbers, you should see your phone number, click on it.
    - You should land on the Voice Configuration page
        - For the Configure with dropdown menu, make sure to select 'Webhook, TwiML Bin, Function, Studio Flow, Proxy Service'
        - For both the 'A call comes in' and 'Primary handler fails' dropdown menu, select 'Twiml Bin' option for them and then for the TwiML Bin dropdown menus for each of them, select the name of the Twiml bin you just created, in the example from the previous step it would be called 'voice-agent', make sure to save your changes.
- Next go back to the Active numbers page and you should see Twiml bin associated with your Twilio phone number, click on it, and then you will see a URL in the properties section, copy it and paste it as your Twilio TwiML URL in your .env file.

        

### Deepgram API setup
- Create an account on deepgram if you haven't already, or login otherwise, this will be our voice AI API
- Deepgram provides $200 of free credits, you can pay as you go if you run out.
- Follow the steps to create an API key and copy it to your .env Deepgram API key value.


### Trigger an outbound test call
Before triggering an outbound call, you must make sure ngrok is up and running, and then run: python main.py
This will start the server for deepgram and twilio.

```
python dialer.py --to +14155551234 --doctor-name "Dr. Doe MD"
```

- Uses `TWILIO_FROM_NUMBER` and `TWILIO_TWIML_URL` from your environment by default.
- Override the defaults with `--from-number` or `--twiml-url` if you need to test alternate flows.
- Pass `--doctor-name "Dr. Smith"` to personalize the greeting; if omitted it defaults to “doctor's office.” The value is stored in `call_context.json` for the next call.

### Dial from a CSV list

Create a CSV (UTF-8) with headers such as `Provider Name` and `Phone Number`:

```
Provider Name,Phone Number
John Doe, MD,(201) 555-5555 phone
Jane Doe, DO,(888) 777-7777 phone
```

Then run:

```
python dialer.py --csv clinics.csv --delay-seconds 5
```

- Numbers are normalized to E.164 automatically; text like “phone” or “press 1” is stripped.
- The script calls each entry sequentially, waiting the optional delay between calls (default 0 seconds).
- Each call waits until Twilio reports a terminal status before the next call begins so the correct phone metadata stays aligned with the on-call AI session.
- If the phone column (or a `DTMF` column) includes instructions such as `(press 2)` or `press 1 then 3`, the dialer automatically sends those digits via Twilio before handing control to the AI. Leave the field empty if no IVR navigation is needed.

### Web UI prototype (Django)

A starter dashboard lives under `voice_ui/` and currently stubs all actions so you can iterate on the layout before wiring backend logic.

```
cd voice_ui
python manage.py runserver 8001
```

Then visit `http://localhost:8001/` to try:
- **Start Server** button (launches `ngrok http 8000` + `python main.py`)
- **Single Call** form (doctor name + phone)
- **CSV Campaign** upload (accepts CSV + delay)
- **Clinic table** with refresh button showing placeholder data

The Start Server button launches both `ngrok http 8000` and `python main.py` (logs under `logs/`). The Single Call form runs `python dialer.py --to ... --doctor-name ...` in the background, and the Clinics tab still shows placeholder data until wired to the real database.

