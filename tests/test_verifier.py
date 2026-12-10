import pytest
from agents.verifier_agent import generate_questions, evaluate_answers, can_attempt

def test_question_generation_no_leak():
    found = {'hidden_detail': 'Sticker says "Math Club"'}
    questions = generate_questions(found)
    assert all('Math Club' not in q for q in questions)
    assert all('sticker' in q.lower() or 'feature' in q.lower() for q in questions)

def test_valid_owner_passes():
    found = {'hidden_detail': 'Sticker says "Math Club"'}
    answers = ['math', 'club']
    status, conf = evaluate_answers(found, answers)
    assert status == 'VERIFIED'
    assert conf > 0.9

def test_impostor_fails():
    found = {'hidden_detail': 'Sticker says "Math Club"'}
    answers = ['wrong', 'answer']
    status, conf = evaluate_answers(found, answers)
    assert status == 'REJECTED'
    assert conf < 0.5

def test_lockout():
    assert can_attempt(0)
    assert can_attempt(2)
    assert not can_attempt(3)
