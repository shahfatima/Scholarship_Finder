<img width="1128" height="526" alt="image" src="https://github.com/user-attachments/assets/7a79b824-9865-451c-a947-4ba980bd51e4" /># Scholarship Finder AI

A web app that helps Pakistani students find scholarships from official sources.
Select your degree level, field of study, and target country, and the app shows matching scholarships with eligibility, required documents, and a link to apply on the official site.

**Live demo:** https://scholarship-finder-oehu.onrender.com

## Features

- Search by degree level (BS, MS, PhD), field of study, and country
- Optional filters: university, CGPA, IELTS score
- Results from official government, foundation, and university pages
- Sorted by nearest deadline
- Flagship programmes for Pakistani students: HEC, Fulbright, Chevening, DAAD, Commonwealth, Erasmus Mundus
- LLM fallback chain for reliable results


## Tech Stack

- Python (backend)
- JavaScript, HTML, CSS (frontend)
- Groq (LLM)
- Serper (web search)

## Setup

1. Clone the repo:
   ```
   git clone https://github.com/shahfatima/Scholarship_Finder.git
   cd Scholarship_Finder
   ```
2. Install the requirements:
   ```
   pip install -r requirements.txt
   ```
3. Create a `.env` file in the project folder and add your keys:
   ```
   GROQ_API_KEY=your_groq_key
   SERPER_API_KEY=your_serper_key
   OPENROUTER_API_KEY=your_openrouter_key

   ```
4. Run the app:
   ```
   python app.py
   ```

## Note

Always verify deadlines and eligibility on the official scholarship portal.

## Author

Made by Fatima Muzamil
