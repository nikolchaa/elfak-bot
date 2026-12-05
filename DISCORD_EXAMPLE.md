# Example Discord Embed

Each new article is posted as one embed.

## Embed structure

- **Author**: "SIP Elfak", linking to the site
- **Title**: article title (max 256 characters), linking to the article
- **Description**: article text as Markdown (max 4096 characters)
- **Fields**: publication date and category
- **Thumbnail**: the article's first image; shown full size when the text is under 100 characters
- **Timestamp**: publication date and time
- **Footer**: "SIP Elfak Bot"
- **Color**: blue (`#0099FF`)
- **Username**: "Elfak SIP"

## Example JSON payload

```json
{
  "embeds": [
    {
      "author": { "name": "SIP Elfak", "url": "https://sip.elfak.ni.ac.rs" },
      "title": "Пример обавештења",
      "url": "https://sip.elfak.ni.ac.rs/article/nastava/primer",
      "description": "Објављен је **распоред часова**.\n\nРачунарство и информатика | [III](https://sip.elfak.ni.ac.rs/downloads/primer.pdf)\n\nВише информација: https://example.com/prijava",
      "color": 39423,
      "timestamp": "2026-12-04T14:43:00+01:00",
      "fields": [
        { "name": "📅 Објављено", "value": "Пет, 4. Дец, 2026. у 14:43", "inline": true },
        { "name": "📂 Категорија", "value": "Настава", "inline": true }
      ],
      "footer": { "text": "SIP Elfak Bot" }
    }
  ],
  "username": "Elfak SIP",
  "avatar_url": "https://example.com/avatar.png"
}
```

## Rate limiting

The bot waits 2 seconds between messages. If Discord answers with a rate limit, it waits as long as Discord asks and tries again.
