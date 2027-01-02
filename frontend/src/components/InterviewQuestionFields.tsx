import { newQuestion, type Criterion, type Question } from './interviewPreparationApi'

export function InterviewQuestions({ questions, criteria, onChange, limit, label }: {
  questions: Question[]
  criteria: Criterion[]
  onChange: (questions: Question[]) => void
  limit: number
  label: string
}) {
  function edit(id: string, patch: Partial<Question>) {
    onChange(questions.map(question => question.id === id ? { ...question, ...patch } : question))
  }

  return <div className="staff-form">
    {questions.map((question, index) => <fieldset className="staff-form staff-interview-rounds__row" key={question.id}>
      <legend>{label} {index + 1}</legend>
      <label>{label} {index + 1} text
        <textarea rows={2} value={question.text} required maxLength={800}
          onChange={event => edit(question.id, { text: event.target.value })} />
      </label>
      <p>Linked criteria</p>
      <div className="staff-inline-actions">
        {criteria.map((criterion, position) => <label key={criterion.id}>
          <input type="checkbox" checked={question.criterion_ids.includes(criterion.id)} onChange={event => {
            const criterionIds = event.target.checked
              ? [...question.criterion_ids, criterion.id]
              : question.criterion_ids.filter(id => id !== criterion.id)
            edit(question.id, { criterion_ids: criterionIds })
          }} />
          {criterion.label || 'Criterion ' + (position + 1)}
        </label>)}
      </div>
      <div className="staff-inline-actions">
        <button type="button" className="staff-button" aria-label={'Remove ' + label.toLowerCase() + ' ' + (index + 1)}
          disabled={questions.length <= 1}
          onClick={() => onChange(questions.filter(item => item.id !== question.id))}>Remove</button>
      </div>
    </fieldset>)}
    <div className="staff-inline-actions">
      <button type="button" className="staff-button" disabled={questions.length >= limit || !criteria.length}
        onClick={() => onChange([...questions, newQuestion(criteria)])}>Add {label.toLowerCase()}</button>
    </div>
  </div>
}
