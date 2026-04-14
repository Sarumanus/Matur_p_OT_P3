import instaloader

L = instaloader.Instaloader()
L.login('_alekseit_', 'AlekseiAleksei18012005')  # nebo použij L.login('username', 'password') — méně bezpečné

hashtag = 'crypto'
posts = instaloader.Hashtag.from_name(L.context, hashtag).get_posts()

urls = []
for post in posts:
    urls.append(f"https://www.instagram.com/p/{post.shortcode}/")
    if len(urls) >= 80:
        break

for url in urls:
    print(url)
