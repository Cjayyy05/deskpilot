# Set up the DeskPilot Sheet

This guide turns an empty Google Sheet into the DeskPilot ticket log and adds the DeskPilot menu. It takes about 15 minutes. You do not need to write code. You will copy and paste two files.

> **Not yet tried in a real Google account.** These steps follow Google's documentation as of 20 December 2026. Steps marked **(not verified)** could not be checked, because no project Google account existed yet. If the screen looks different, follow what the screen says, and note it so this guide can be fixed.

## What you need

- The project's Google account, signed in in your browser.
- The address of the n8n webhook and its secret, from the person who built the "Send approved reply" workflow in n8n. You can add these later. The menu tells you if they are missing.
- The DeskPilot files. You need two:
  - `apps-script/dist/DeskPilot.gs` (the script, one long file)
  - `apps-script/src/appsscript.json` (the permissions file)

## 1. Make the spreadsheet

1. Go to [sheets.google.com](https://sheets.google.com) and start a blank spreadsheet.
2. Click "Untitled spreadsheet" at the top left and name it `DeskPilot tickets`.
3. Open **File > Settings**. Set the time zone to the one the support team works in. The demo shop uses Eastern Time (New York). **(not verified)**

## 2. Add the script

1. In the spreadsheet, open **Extensions > Apps Script**. A new tab opens with the script editor.
2. At the top left, click "Untitled project" and name it `DeskPilot`.
3. On the left you see a file called `Code.gs`. Click it. Select everything in it and delete it.
4. Open `apps-script/dist/DeskPilot.gs` on your computer, select all of it, copy it, and paste it into `Code.gs`.
5. Click the save icon (or press Ctrl+S).

## 3. Add the permissions file

The permissions file tells Google exactly what the script may do. Without it, Google would ask for more access than DeskPilot needs.

1. In the script editor, click the gear icon on the left (**Project Settings**).
2. Tick **Show "appsscript.json" manifest file in editor**.
3. Click the angle brackets icon on the left (**Editor**). A file called `appsscript.json` now shows in the file list. Click it.
4. Delete everything in it. Paste in the contents of `apps-script/src/appsscript.json`.
5. Save.

The file asks for three permissions:

| What Google will show | Why DeskPilot needs it |
| --- | --- |
| See, edit, create and delete only the spreadsheet this script is in **(wording not verified)** | To read tickets and write the `Approvals`, `Daily` and `Cleaned` tabs. It cannot open your other files |
| Connect to an external service | To tell n8n to send, reject or retry a reply |
| See your primary Google account email address | To record who approved each reply |

## 4. Put in the n8n address and secret

These two values are kept in the script's settings, not in the code, so they never end up in the project's files.

1. In the script editor, click the gear icon (**Project Settings**).
2. Scroll to **Script Properties**. Click **Add script property**.
3. Add these two, exactly as written on the left:

   | Property | Value |
   | --- | --- |
   | `DESKPILOT_WEBHOOK_URL` | The webhook address from n8n. It must start with `https://`. |
   | `DESKPILOT_WEBHOOK_SECRET` | The secret n8n checks. At least 16 characters. Ask the person who set up n8n. |

4. Click **Save script properties**.

Important things to know:

- **A `localhost` address will not work.** The script runs on Google's computers, not yours, so it cannot reach n8n on your own computer. n8n must have a public `https://` address. The person running n8n decides how.
- **Anyone who can edit this spreadsheet can open the script and read the secret.** Only give edit access to people who should be able to approve replies.
- Use a different secret from the agent service's key.

## 5. Run setup

1. Go back to the spreadsheet tab and reload the page. After a few seconds a **DeskPilot** menu appears next to **Help**.
2. Click **DeskPilot > Set up or repair this Sheet**.
3. The first time, Google asks you to allow the script. Click **Continue**, pick the project account, and allow the three permissions. Because the script is new and unpublished, Google may show a warning page. On that page, click **Advanced**, then **Go to DeskPilot (unsafe)**. **(not verified: the exact wording on this page)**
4. Click the menu item again if setup did not start after you allowed it.
5. A message lists what was done. You now have five tabs:

| Tab | What it is | Do you type in it? |
| --- | --- | --- |
| `Tickets` | One row per ticket. n8n adds rows here | Only in the `final_reply` column, when you edit a reply |
| `Approvals` | Tickets waiting for a person, copied from `Tickets` | No. It updates by itself |
| `Daily` | Tickets per day, category and decision. The dashboard reads it | No. It updates by itself |
| `Raw import` | A messy dataset for the cleaning demo | Only to import data |
| `Cleaned` | The result of the cleaning function | No. The script writes it |

If you type in `Approvals` or `Daily`, Google shows a warning first. That is on purpose.

Running setup again is safe. It never deletes rows or columns. It adds any missing `Tickets` columns at the end, and it rebuilds `Approvals` and `Daily`. Run it again after anyone changes the `Tickets` columns.

## 6. Check the settings

Click **DeskPilot > Check settings**. It shows whether the address and secret are filled in. It never shows the secret itself.

## 7. Share the spreadsheet

Use the **Share** button and give **Editor** access to the people who approve replies. Each person sees the permission request the first time they use the menu.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| No DeskPilot menu | Reload the spreadsheet. Check that `Code.gs` is saved |
| "DeskPilot is not set up yet" | Step 4: add the two script properties |
| "must be a full web address that starts with https://" | The webhook address is wrong or uses `http://` |
| "could not read the email of your Google account" | Sign in to Google in this browser. If it keeps happening for someone who is not the owner, tell the project owner |
| A permissions error that mentions `script.container.ui` | Add `"https://www.googleapis.com/auth/script.container.ui"` to the list in `appsscript.json`, save, and try again. Tell the project owner so the file can be fixed |
| `Daily` shows `#ERROR!` or `#NAME?` | Tell the project owner. The formula has not been tried in a real Sheet yet |
