import { aiTransparencyContent } from './aiTransparencyContent'

export default function AiTransparencyNotice() {
    return (
        <section className="ai-transparency" aria-label="AI and your application data">
            <h2>AI and your application data</h2>

            <dl>
                <dt>How AI helps screen your CV</dt>
                <dd>{aiTransparencyContent.screening}</dd>

                <dt>How AI helps with decisions</dt>
                <dd>{aiTransparencyContent.decisions}</dd>
                
                <dt>How long your data is kept</dt>
                <dd>{aiTransparencyContent.retention}</dd>
            </dl>
        </section>
    )
}
