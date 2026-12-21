import Init

namespace ReadingDemo
def name : String := "אַהֲרֹן"
def witness : List String := ["the", "sea", "יָם", "ἡ θάλασσα", "tab\tquote\""]
def uses (s : String) : List String := s :: witness

theorem words : witness = ["the", "sea", "יָם", "ἡ θάλασσα", "tab\tquote\""] := rfl
theorem sameName : name = "אַהֲרֹן" := rfl
theorem empty : uses "" = "" :: witness := rfl
theorem mixed : uses "א" = "א" :: witness := rfl
end ReadingDemo
