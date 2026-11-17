import { fireEvent, render, screen } from '@testing-library/react'
import { Counts, RiskUncertainty } from '../components/Badges'
import { VerifyButton } from '../components/VerifyButton'

describe('risk and uncertainty display', () => {
  it('shows risk and uncertainty as two separate numbers', () => {
    render(<RiskUncertainty risk={67.35} band="High" uncertainty={0.1095} label="Low" />)
    expect(screen.getByTestId('risk-value')).toHaveTextContent('67.3')
    expect(screen.getByTestId('uncertainty-value')).toHaveTextContent('0.11')
    expect(screen.getByText('High')).toBeInTheDocument()
    expect(screen.getByText('Low')).toBeInTheDocument()
  })

  it('shows n/a, not zero, when nothing is scored', () => {
    render(<RiskUncertainty risk={null} band={null} uncertainty={null} />)
    expect(screen.getByTestId('risk-value')).toHaveTextContent('n/a')
    expect(screen.getByTestId('uncertainty-value')).toHaveTextContent('n/a')
  })

  it('keeps confirmed, potential and unverified counts apart', () => {
    render(<Counts c={{ confirmed: 4, potential: 1, unverified: 2 }} />)
    expect(screen.getByTitle('confirmed')).toHaveTextContent('4')
    expect(screen.getByTitle('potential')).toHaveTextContent('1')
    expect(screen.getByTitle('unverified')).toHaveTextContent('2')
  })
})

describe('verify button', () => {
  it('is not rendered for a user without the verify permission', () => {
    const { container } = render(<VerifyButton canVerify={false} onVerify={() => undefined} />)
    expect(container).toBeEmptyDOMElement()
    expect(screen.queryByText(/verify cause/i)).toBeNull()
  })

  it('needs a rationale before a QM can confirm', () => {
    const onVerify = vi.fn()
    render(<VerifyButton canVerify onVerify={onVerify} />)
    fireEvent.click(screen.getByText('Verify cause'))
    const confirm = screen.getByText('Confirm verification')
    expect(confirm).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Rationale'), { target: { value: 'lab report 12 matches' } })
    fireEvent.click(confirm)
    expect(onVerify).toHaveBeenCalledWith('lab report 12 matches')
  })
})
