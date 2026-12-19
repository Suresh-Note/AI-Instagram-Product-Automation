# AI Instagram Product Automation

AquaCart publishes one product per day to Instagram. The n8n workflow selects the next enabled product from Google Sheets, generates a product image with FLUX.1 Schnell and writes a caption with three hashtags using Groq. Cloudinary hosts the JPEG for Instagram.

[Open the n8n workflow file](Daily%20Instagram%20Product%20Post.json) ? [View the sample catalog](Products.csv)

## Example output

<img src="Instagram-preview.jpg" alt="AI-generated AquaCart product preview" width="360">

## Try it without a live account

The exported workflow is inactive. Import it in n8n, enable **Use offline samples?** and run **Preview without posting**. Inspect **Review image and caption**. Leave the schedule unpublished while evaluating the sample.

## Local checks

Tested on Windows with n8n 2.49.7, Node.js 24.14.1 and Python 3.12.9. Run these checks from PowerShell in the project directory. They do not publish to Instagram.

~~~powershell
node --test test-workflow.cjs
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest test_schedule
~~~

## Import into a fresh n8n installation

1. Import **Daily Instagram Product Post.json** and leave it unpublished during setup. The export has no user credentials. For an offline demo set the first boolean in **Use offline samples?** to true and run **Preview without posting**.
2. Import **Products.csv** into Google Sheets in a tab named **Products**. Select the spreadsheet and Google Sheets OAuth credential in **Read Products**.
3. In **Account settings**, enter the Cloudflare account ID, Cloudinary cloud name and Instagram professional account ID.
4. Create separate n8n Bearer Auth credentials for Groq, Cloudflare Workers AI and Meta. Use the Meta credential for the quota check, container creation, processing status and publishing requests. In **Host JPEG on Cloudinary**, configure Basic Auth with the Cloudinary API key and secret and allow uploads to the instagram-products folder.
5. Set **Use offline samples?** to false. Select **Preview without posting** beside **Execute workflow** and run it. Check the output in **Review image and caption**. Publish the workflow only when ready to post daily.

## Daily operation

The scheduler reads **INSTAGRAM_POST_TIME** in **Asia/Kolkata** time. Keep the Windows computer awake, online and running n8n. If the server has stopped, open the scheduler under the same Windows account.

1. Edit the **Products** tab specified by **Read Products**. The local CSV is an example. Use a unique `id` and fill in `name`, `description`, `appearance` and `enabled`. Use TRUE to include a row and FALSE to skip it. Describe the product's shape, mounting, colour and visible parts.
2. The workflow selects the enabled row after the last successful product, wrapping to the first row. It skips a second scheduled run on a date with a saved receipt.
3. It checks the Instagram publishing quota, asks Groq for a caption with three distinct hashtags, generates an image and hosts a JPEG on Cloudinary. Cloudflare Workers AI runs FLUX.1 Schnell in place of Hugging Face because the existing Cloudflare account can run it with the free allocation and return image data directly to n8n.
4. Only a production schedule run creates an Instagram container. The workflow checks processing up to five times and publishes only on `FINISHED`. **Save publication receipt** records the product ID, local date and Instagram media ID.

## Preview and verify

- Run **Preview without posting**. It uses live services and uploads a publicly accessible image to Cloudinary. Open **Review image and caption** and inspect `imageUrl` and `caption`. Each run generates new content. A preview does not advance the rotation.
- For offline samples in the editor, change the first boolean in **Use offline samples?** to true and run the manual trigger. Restore false for real previews.
- Run `node --test test-workflow.cjs` to check the exported workflow's selection, validation, publication guards and status handling locally.
- For a live demonstration, show the schedule, the completed scheduled execution in **Executions**, its receipt and the matching Instagram post. A manual preview has no public post.

## Troubleshooting

If an execution fails, check the first failed node in **Executions**. If publishing timed out or a receipt is missing, inspect Instagram before retrying. A successful post with a lost response may have no local receipt.

Keep keys in n8n credentials and the private local `.env` file. Updating that file alone does not refresh n8n. Update the corresponding n8n credential when rotating a key. The four Instagram requests share one Meta bearer credential. Reconnect **Read Products** if Google revokes or expires access. External Google OAuth projects in Testing have a [seven-day refresh-token limit for Sheets access](https://developers.google.com/identity/protocols/oauth2#expiration).


## Windows schedule helper

Work in a private copy outside the Git repository before adding account details or replacing the workflow export. The optional Windows scripts use the local n8n CLI and its default SQLite installation. Create a Python 3.12 virtual environment named .venv and install requirements.txt. Replace `YOUR_N8N_WORKFLOW_ID` in `instagram_preview.py`, `Start-Instagram.ps1` and `Run-Instagram.bat` with the ID of your imported workflow. After connecting credentials and publishing, save a private local JSON export with the same name and only the name, nodes, connections, settings and active fields. Set active to false in the file. The helper checks this export against the installed version before changing a time. Do not share the personalized export.
Copy .env.example to .env and set the desired time. Schedule-Instagram.bat starts the schedule monitor. Run-Instagram.bat generates a preview and opens it alongside the latest published post in Chrome. To enable the second tab, set INSTAGRAM_ACCESS_TOKEN in your private .env file to the Meta token for the publishing account. Until the workflow has a verified post link, only the preview opens. Running the preview never publishes a post.

## Choose the public posting time on this PC

Edit the first two settings in the private `.env` file. For a single interview demonstration at 2:30 PM India time, use the following example.

~~~dotenv
INSTAGRAM_POST_TIME=14:30
INSTAGRAM_SCHEDULE_MODE=today
~~~

Use `daily` for a recurring time or `today` for a one-time change. Choose a time at least two minutes ahead. Save both settings together. Double-click **Schedule-Instagram.bat** to start n8n and sync the file. While this window is open, saving a valid time or mode automatically updates the public posting schedule. No second time entry or confirmation is required. Keep the file private when screen sharing.

Wait for the active time in the window to match the saved settings. Refresh the n8n editor to see the new time. Closing the window stops checking for edits. The last schedule stays active in n8n. Reopen **Schedule-Instagram.bat** after restarting the PC or editing the file with the window closed. Invalid values leave the last active schedule in place. To stop posting, unpublish the workflow in n8n. Keep the computer awake, online and running n8n for each post.

The scheduler uses the installed workflow and checks for changed drafts, running jobs and a same-day receipt. A daily time that has already passed starts tomorrow. Saving a new time replaces a pending one-time selection. A one-time selection uses an extra cron rule with a date check. Only the selected date can use that extra time. Saving a regular daily time clears it.

## Double-click to generate a preview

In Windows File Explorer, double-click **Run-Instagram.bat**. Wait for a Chrome window with two tabs. The first shows a fresh preview for the next product. The second opens the last product published by this workflow on Instagram. The two products can differ. If Chrome is unavailable, the launcher uses the default browser.

The launcher starts n8n if needed and runs the manual trigger. It reads the latest publication receipt and requests the matching Instagram link from Meta. A local cache stores only the post ID and public link. If no matching link is available, only the preview opens. Each preview uses provider quotas and uploads a publicly accessible JPEG to Cloudinary. It does not publish to Instagram or advance the rotation.

Use **Copy caption** for the text and hashtags, **Save image** for the photo and **Open hosted image** for its URL. The latest successful result is saved here in **Instagram-result.html**, **Instagram-preview.jpg** and **Instagram-caption.txt**. Open the HTML file again to view it without making new API calls. Save a copy before another run if you want to keep an older preview.

The batch file uses this PC's installed n8n workflow. If a step fails, read the console message and check **Executions** in n8n. An earlier successful preview may still be on disk. The generated time appears at the bottom of the page.
