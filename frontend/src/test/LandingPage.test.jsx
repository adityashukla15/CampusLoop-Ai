import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import LandingPage from '../pages/public/LandingPage'

describe('LandingPage', () => {
  it('renders the product heading and primary actions', () => {
    render(<MemoryRouter><LandingPage /></MemoryRouter>)
    expect(screen.getByRole('heading', { level: 1, name: /^Your Campus/i })).toBeInTheDocument()
    expect(screen.getAllByText(/Get Started/i).length).toBeGreaterThan(0)
  })
})
