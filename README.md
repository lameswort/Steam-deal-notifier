# Team
Ian Barnes, Brian Ellsworth, Colby Jacobs
# Problem Statement
We propose to develop software for keeping you notified on your Steam wishlist. Many people have accumulated large wishlists on Steam, and the majority of those people just sit on their wishlists without actually playing the games they are interested in.

When a game on your wishlist goes on sale, Steam already has an option to notify you. However, Steam does not inform you whether that sale is actually a good deal compared to previous discounts.

What we aim to accomplish with our software, is to have an application that will both notify you of a sale and also cross reference that deal with the game's timeline of sales, to both inform you of the current discount, if that discount is a good deal for that game based on its previous sales and also how
often the game may be going on sale.
# Operation / How to Use
The program allows to user to access not only the aforementioned games on their Steam Wishlist but also add games directly to the program without logging into steam. below is a brief How To guide
- API Keys
    - Before the User can add games from the steam they must insert both the API Key for Steam and The API Key for IsThereAnyDeal, this can be done by clicking on the 'ENTER API KEYS' button in the main window. this will open a new window titled 'API Keys' where the User can type in the API keys into their respective widgets and then click apply, the program will display what keys have been added in the bottom of the new window.

- Steam Wishlist
    - The program has two lists, 'Wishlist' and 'Directly Added Games', The selected list is indicated by whatever button is darker. The default list is 'Wishlist', this one corresponds to the Users actual Steam Wishlist, To add your Wishlist, first make sure your in the 'Wishlist' tab, then click the 'Log Into Steam' button, this will open a web page where the user can log into Steam. once logged in, return to the application, and click 'Refresh Wishlist', this will load your wishlist onto the program, in pages, 25 games per page. to switch Steam accounts, click 'Sign Out' and repeat the process with the other account. your wishlist is saved to a file called 'wishlist.json' in the your root directory.
   
- Directly Added Games
    - The Second List is titled 'Directly Added Games', this list allows the User to add games to the program WITHOUT logging into Steam. to use this list. make sure that you are under the 'Directly Added Games' tab, to add games, click on 'Search For Games', a new window titled 'Search For Games' will pop up, in this window there is a search bar, and a scrollable frame, to search for a game, simply enter the game your looking for into search bar and click 'Search' results will show up in pages, 25 games per page, to add a game to the list, click 'Track', if a game is already tracked, the button will be greyed out and display 'tracked'. The list is saved to file called 'direct_games.json' in your root directory.
   
- Price History / Price Targets
    - To see Price History for any game, simply go to the game item in the list and click the 'History' button, this brings up a matplotlib graph, with the lowest price for your game in the last 12 months, to use price targets, click the 'Target' button, it will ask you to input a price, when you do so, the tracked price will appear underneath the actual game price on the item in the list. the program will notify you when the game hits the target price or below.
   
- Other
    - The program also has sound, to notify the user, to turn it off, the option to turn off the sound is in the 'ENTER API Keys' tab, it can be turned off by clicking checkbox.
# Stakeholder Analysis
The application will be of use to people who play games on PC or through the Steam marketplace. 

The main appeal is for people who have large wishlists, but can be useful to anyone who wishlists games on Steam.
# Key Features
- Steam Wishlist integration: sign in to your steam ID to retrieve your steam wishlist

- Game info: displays artwork and current game prices are listed within the list.

- Price history: View up to 12 months of price history prices.

- Sale notifications: receive an alert for when their are discounts
# Requirements
- Windows OS

- Internet connection

- Steam API key

- IsThereAnyDeal API key for price history
# Technologies Used

● Python

● Steam API

● IsThereAnyDeal API

● Steam price history archives

● CustomTkinter Library - For UI Design

● Pillow Library - For Images

● MatPlotLib library - For Creating Price History Charts.
# Scrum Process
This project follows Scrum practices using:

● GitHub Issues

● GitHub Projects

● Pull Requests

● Sprint Reviews

● Sprint Retrospectives

# Repository Structure
This repository is organized into the following folders:

● /docs Scrum documents

● /src Application source code

● /test Test code
