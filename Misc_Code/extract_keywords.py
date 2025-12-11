"""
Utility script to extract meaningful keywords from product descriptions using KeyBERT.
"""
from keybert import KeyBERT

# Initialize model once at module level for efficiency
kw_model = KeyBERT('sentence-transformers/all-MiniLM-L6-v2')


def extract_keywords_from_description(text):
    """
    Extract meaningful keywords from product description.
    
    Args:
        text (str): Product description text
        
    Returns:
        list: List of tuples (keyword_phrase, score)
    """
    keywords = kw_model.extract_keywords(
        text,
        keyphrase_ngram_range=(1, 3),   # allow 1–3 word phrases
        stop_words='english',
        top_n=10,                       # how many phrases you want
        use_mmr=True,                   # diversify results
        diversity=0.5
    )
    return keywords


# Example 1: Dining chair
if __name__ == '__main__':
    print("=" * 80)
    print("Example 1: Dining Chair")
    print("=" * 80)
    text1 = "Rekker dining chair with solid wood frame, warm brown finish, " \
           "upholstered seat for comfort and a clean modern silhouette."
    
    keywords1 = extract_keywords_from_description(text1)
    print(f"\nProduct Description: {text1}\n")
    print("Extracted Keywords:")
    for phrase, score in keywords1:
        print(f"  {phrase} -> {score:.3f}")
    
    # Example 2: Bedroom set
    print("\n" + "=" * 80)
    print("Example 2: Bedroom Set")
    print("=" * 80)
    text2 = "BESSIE 6 PC BEDROOM SET 180X200 CM - WHITE. Complete bedroom " \
           "furniture set including bed frame, nightstands, dresser and mirror. " \
           "Modern design with elegant white finish and ample storage space."
    
    keywords2 = extract_keywords_from_description(text2)
    print(f"\nProduct Description: {text2}\n")
    print("Extracted Keywords:")
    for phrase, score in keywords2:
        print(f"  {phrase} -> {score:.3f}")
    
    # Example 3: Sofa
    print("\n" + "=" * 80)
    print("Example 3: Sofa")
    print("=" * 80)
    text3 = "Luxury 3-seater sofa with premium fabric upholstery, deep cushions " \
           "for maximum comfort, elegant curved arms, and sturdy hardwood frame. " \
           "Available in multiple color options."
    
    keywords3 = extract_keywords_from_description(text3)
    print(f"\nProduct Description: {text3}\n")
    print("Extracted Keywords:")
    for phrase, score in keywords3:
        print(f"  {phrase} -> {score:.3f}")


